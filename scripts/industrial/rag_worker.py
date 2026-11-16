"""Persistent retrieval subprocess; independent train/model interpreter."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.rag.retrieval import Retriever
from industrial_agent.rag.neural import QwenRetrieval


def main():
    p=argparse.ArgumentParser();p.add_argument('--device',default='cpu',choices=['cpu','cuda:0']);p.add_argument('--evaluate',action='store_true');p.add_argument('--corpus');p.add_argument('--evaluation-output',default='/opt/industrial-rag/evaluation.json');args=p.parse_args()
    if args.evaluate and Path(args.evaluation_output).exists():raise ValueError('evaluation report exists; choose a new immutable output')
    neural=QwenRetrieval(device=args.device);retriever=Retriever(args.corpus,neural=neural)
    if args.evaluate:
        chunks=retriever.chunks
        queries=[{'query':c['title'],'expected':c['id']} for c in chunks[:20]]
        queries += [{'query':q,'expected':cid} for q,cid in [('冷凝器水流丢失，检查水泵过滤器和流量开关','daikin08_6.3.2'),('蒸发器失流报警','daikin08_6.3.4'),('冷凝器温度传感器故障','daikin08_6.2.1'),('紧急停机报警','daikin08_6.3.3')]]
        asset={'brand':'Daikin','model':'EWWD-VZXS','controller':'MicroTech','revision':'08','cooling_type':'water_cooled','options':{k:True for k in ['flexible_current_limit','demand_limit','setpoint_reset','energy_meter','rapid_recovery_module','leak_detector','oil_level_switch','high_temperature_application']},'configuration':{'external_fault_input_mode':'event','application_mode':'heat'}}
        rows=[]
        for mode in ['bm25','hybrid','hybrid_rerank']:
            for q in queries:
                start=time.monotonic();result=retriever.search(asset,q['query'],mode=mode,top_k=5)
                ids=[x['id'] for x in result['evidence']]
                rows.append({'mode':mode,'query':q['query'],'expected':q['expected'],'rank':ids.index(q['expected'])+1 if q['expected'] in ids else None,'seconds':time.monotonic()-start,'returned':ids})
        negatives=[]
        for field,value in [('brand','Other'),('model','Other'),('controller','Other'),('revision','07'),('revision',None),('model',None)]:
            a={**asset,field:value};r=retriever.search(a,'water flow',mode='hybrid_rerank');negatives.append({'field':field,'value':value,'status':r['status'],'returned':len(r['evidence'])})
        batch_a=neural.rerank('condenser water flow loss',chunks[:3]);old=neural.batch_size;neural.batch_size=1
        batch_b=neural.rerank('condenser water flow loss',chunks[:3]);neural.batch_size=old
        batch_diff=max(abs(batch_a[k]-batch_b[k]) for k in batch_a)
        out=Path(args.evaluation_output)
        result={'rows':rows,'negative_queries':negatives,'model_version':neural.version,'batch_score_max_difference':batch_diff,'corpus_hash':retriever.corpus_hash,
            'summary':{m:{'queries':len(queries),'recall_at_5':sum(r['rank'] is not None for r in rows if r['mode']==m)/len(queries),'mrr_at_5':sum(1/r['rank'] if r['rank'] else 0 for r in rows if r['mode']==m)/len(queries)} for m in ['bm25','hybrid','hybrid_rerank']},
            'query_set':'24 positive +6 negative development queries; title queries are initial diagnostics, not generalization proof','citation_hashes_verified':all(__import__('hashlib').sha256(c['original_text'].encode()).hexdigest()==c['content_hash'] for c in chunks)}
        out.parent.mkdir(parents=True,exist_ok=True)
        with out.open('x') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
        print(json.dumps({'evaluation':str(out),'batch_difference':batch_diff}),flush=True);return
    print(json.dumps({'ready':True,'models':neural.version,'chunks':len(retriever.chunks),'corpus':str(retriever.path),'corpus_hash':retriever.corpus_hash,'profile_source':retriever.profile_source,'relevance_policy':retriever.policy}),flush=True)
    for line in sys.stdin:
        try:
            q=json.loads(line);started=time.monotonic();r=retriever.search(q['asset'],q['query'],mode=q.get('mode','hybrid_rerank'),top_k=q.get('top_k',16))
            print(json.dumps({'ok':True,'result':r,'seconds':time.monotonic()-started},ensure_ascii=False),flush=True)
        except Exception as e:print(json.dumps({'ok':False,'error_kind':type(e).__name__,'error':str(e)}),flush=True)


if __name__=='__main__':main()
