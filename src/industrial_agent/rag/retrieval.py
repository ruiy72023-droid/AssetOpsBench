"""Official-source retrieval with device conditions and relevance abstention."""
import collections
import copy
import hashlib
import json
import math
from pathlib import Path
import re

from .settings import DEFAULT_POLICY,profile

GLOSSARY={'冷凝器':'condenser','冷凝水':'condenser water','蒸发器':'evaporator','失流':'water flow loss','水流丢失':'water flow loss','水流异常':'water flow loss',
 '流量开关':'flow switch','水泵':'water pump','过滤器':'filter','堵塞':'obstruction clogged','通信':'communication','传感器':'sensor','紧急停机':'emergency stop','温度':'temperature','故障':'failure fault','清洗':'cleaning',
 '电能表':'energy meter','电表':'energy meter','油位':'oil level','泄漏':'leakage','乙二醇':'ethylene glycol','丙二醇':'propylene glycol','防冻液':'glycol','排气':'discharge','吸气':'suction','液体':'liquid','油压':'oil pressure','冻结':'freeze','低压':'low pressure','高压':'high pressure','卸载':'unload','设定点':'setpoint','需求限制':'demand limit','电流限制':'current limit','抽空':'pumpdown','倒置':'inverted'}
PROTOCOL='retrieval_v2_conditions_relevance_1'


def rewrite(query):
    additions=[v for k,v in GLOSSARY.items() if k in query]
    return query+' '+' '.join(additions) if additions else query


def tokens(text):return re.findall(r'[a-z0-9]+',text.lower())


def condition_check(asset,chunk):
    unknown=[];unmet=[];observed=[]
    for requirement in chunk.get('applicability_requirements',[]):
        field=requirement['field'];value=asset
        for part in field.split('.'):
            value=value.get(part) if isinstance(value,dict) else None
        expected=requirement['equals'];item={**requirement,'observed':value}
        if value is None or type(value) is not type(expected):unknown.append(item)
        elif value!=expected:unmet.append(item)
        else:observed.append(item)
    return {'status':'NOT_APPLICABLE' if unmet else 'UNCONFIRMED' if unknown else 'CONFIRMED',
            'missing':unknown,'unmet':unmet,'confirmed':observed}


class Retriever:
    def __init__(self,corpus=None,*,neural=None,policy=None):
        active,source=profile() if corpus is None else ({},None)
        self.path=Path(corpus if corpus is not None else active['corpus'])
        self.chunks=[json.loads(line) for line in self.path.read_text().splitlines()]
        if not self.chunks or any(c.get('corpus_schema')!='official_fault_units_v2' or any(k not in c for k in ['source_reading_notes','source_quality_flags','applicability_requirements','summary_zh']) for c in self.chunks):
            raise ValueError('legacy or incomplete corpus metadata: rebuild v2 for online retrieval; historical files remain preserved')
        self.corpus_hash=hashlib.sha256(self.path.read_bytes()).hexdigest();self.neural=neural;self.cache={}
        self.policy={**DEFAULT_POLICY,**active.get('relevance_policy',{}),**(policy or {})}
        if not -1<=self.policy['min_dense_similarity']<=1 or not 0<=self.policy['min_reranker_score']<=1:raise ValueError('invalid relevance policy')
        self.profile_source=source

    def base_candidates(self,asset):
        if any(not asset.get(k) for k in ['brand','model','controller','revision']):return [],'APPLICABILITY_UNCONFIRMED'
        rows=[c for c in self.chunks if str(asset['brand']).casefold()==c['applicability']['brand'].casefold() and asset['model'] in c['applicability']['models']
              and str(asset['controller']).casefold()==c['applicability']['controller'].casefold() and str(asset['revision'])==c['applicability']['revision']]
        return rows,'MATCHED' if rows else 'NO_APPLICABLE_DOCUMENT'

    def allowed(self,asset):
        rows,status=self.base_candidates(asset)
        if not rows:return [],status
        confirmed=[c for c in rows if condition_check(asset,c)['status']=='CONFIRMED']
        return confirmed,'MATCHED' if confirmed else 'APPLICABILITY_UNCONFIRMED'

    def search(self,asset,query,*,mode='hybrid_rerank',top_k=16):
        if mode not in {'bm25','dense','hybrid','hybrid_rerank'}:raise ValueError('unknown retrieval mode')
        if not isinstance(top_k,int) or isinstance(top_k,bool) or top_k<=0:raise ValueError('positive top_k required')
        if not isinstance(query,str) or not query.strip():raise ValueError('nonempty query required')
        base,document_status=self.base_candidates(asset)
        q=rewrite(query)
        common={'query':query,'rewritten_query':q,'mode':mode,'corpus_hash':self.corpus_hash,'protocol':PROTOCOL,
            'document_status':document_status,'answer_status':'NOT_VERIFIED','evidence':[],'conditional_candidates':[],
            'missing_conditions':[],'score_is_diagnostic_probability':False,'model_version':getattr(self.neural,'version',None),
            'relevance_policy':dict(self.policy),'profile_source':self.profile_source,'cache_hit':False,
            'source_policy':'official_manual_verbatim_no_silent_correction'}
        if not base:return {**common,'status':document_status}
        checks={c['id']:condition_check(asset,c) for c in base}
        candidates=[c for c in base if checks[c['id']]['status']!='NOT_APPLICABLE']
        exclusions=[{'id':c['id'],'unmet':checks[c['id']]['unmet']} for c in base if checks[c['id']]['status']=='NOT_APPLICABLE']
        common['condition_exclusions']=exclusions
        if not candidates:return {**common,'status':'NO_APPLICABLE_SECTION'}
        if mode!='bm25' and self.neural is None:raise RuntimeError('requested neural retrieval is not available; no silent BM25 fallback')
        key=hashlib.sha256(json.dumps([PROTOCOL,query,q,asset,self.corpus_hash,mode,top_k,getattr(self.neural,'version',None),self.policy],sort_keys=True).encode()).hexdigest()
        if key in self.cache:return {**copy.deepcopy(self.cache[key]),'cache_hit':True}
        by_id={c['id']:c for c in candidates};docs={k:tokens(c['title']+'\n'+c['original_text']) for k,c in by_id.items()}
        n=len(docs);avg=sum(map(len,docs.values()))/n;df=collections.Counter(t for ts in docs.values() for t in set(ts));qt=tokens(q)
        bm={k:sum(math.log(1+(n-df[t]+0.5)/(df[t]+0.5))*ts.count(t)*2.5/(ts.count(t)+1.5*(0.25+0.75*len(ts)/avg)) for t in qt if t in ts) for k,ts in docs.items()}
        rank_b=sorted(bm,key=lambda k:(-bm[k],k));dense={};ranks={k:{'bm25':i+1} for i,k in enumerate(rank_b)}
        if mode!='bm25':
            dense=self.neural.similarity(q,candidates,self.corpus_hash);rank_d=sorted(dense,key=lambda k:(-dense[k],k))
            for i,k in enumerate(rank_d):ranks[k]['dense']=i+1
        if mode=='bm25':order=rank_b
        elif mode=='dense':order=rank_d
        else:order=sorted(by_id,key=lambda k:(-sum(1/(60+r) for r in ranks[k].values()),k))
        scores={}
        if mode=='hybrid_rerank':
            scores=self.neural.rerank(q,[by_id[k] for k in order[:50]])
            order=sorted(scores,key=lambda k:(-scores[k],k))
        def relevant(k):
            if mode=='bm25':return bm[k]>0
            if mode=='dense':return dense[k]>=self.policy['min_dense_similarity']
            if mode=='hybrid':return bm[k]>0 or dense[k]>=self.policy['min_dense_similarity']
            return scores[k]>=self.policy['min_reranker_score']
        relevant_ids=[k for k in order if relevant(k)]
        evidence=[];conditional=[]
        for k in relevant_ids:
            if checks[k]['status']=='UNCONFIRMED':
                if len(conditional)<top_k:conditional.append({'id':k,'title':by_id[k]['title'],'section':by_id[k]['section'],
                    'condition_check':checks[k],'applicability_status':'UNCONFIRMED'})
            elif len(evidence)<top_k:
                evidence.append({**by_id[k],'applicability_status':'CONFIRMED','condition_check':checks[k],
                    'retrieval_ranks':ranks[k],'bm25_score':bm[k],'dense_score':dense.get(k),'reranker_score':scores.get(k)})
        missing=[{'section':c['section'],**r} for c in conditional for r in c['condition_check']['missing']]
        result={**common,'status':'APPLICABILITY_UNCONFIRMED' if relevant_ids and checks[relevant_ids[0]]['status']=='UNCONFIRMED' else 'MATCHED' if evidence else 'APPLICABILITY_UNCONFIRMED' if conditional else 'INSUFFICIENT_EVIDENCE',
                'evidence':evidence,'conditional_candidates':conditional,'missing_conditions':missing,
                'metadata_complete':all('source_reading_notes' in by_id[k] and 'source_quality_flags' in by_id[k] for k in relevant_ids)}
        self.cache[key]=copy.deepcopy(result)
        return result
