"""Unchanged OEM hybrid retrieval plus a disclosed lexical project-handbook lane."""
import copy,hashlib,json,re
from pathlib import Path
from .rag.retrieval import condition_check
ROOT=Path(__file__).resolve().parents[2]
HANDBOOK=ROOT/'data/industrial/normal_primary_20261117/project_handbook.md'
CHUNKS=ROOT/'data/industrial/normal_primary_20261117/project_handbook.jsonl'
SCHEMA='normal_project_lexical_plus_oem_hybrid_v1'

class NormalKnowledge:
    def __init__(self,oem):
        self.oem=oem;self.chunks=[json.loads(s) for s in CHUNKS.read_text().splitlines()]
        h=hashlib.sha256(HANDBOOK.read_bytes()).hexdigest()
        assert all(c['source_sha256']==h and c['source_authority']=='project_simulation_contract' for c in self.chunks)
        self.metadata={**oem.metadata,'normal_project_retrieval':{'version':SCHEMA,'file':str(CHUNKS),'sha256':hashlib.sha256(CHUNKS.read_bytes()).hexdigest(),'handbook_sha256':h,'ranking':'explicit lexical term overlap; OEM uses unchanged hybrid_rerank; project hits precede OEM hits','hidden_profile_read':False}}
    def search(self,asset,query,*,top_k=16):
        base=self.oem.search(asset,query,top_k=top_k)
        if base['document_status']!='MATCHED':return base
        terms=set(re.findall(r'[a-z0-9_]+',query.lower()))
        ranked=[]
        for chunk in self.chunks:
            check=condition_check(asset,chunk)
            if check['status']!='CONFIRMED':continue
            hits=[t for t in chunk['retrieval_terms'] if t.lower() in query.lower() or t.lower() in terms]
            if hits:ranked.append((len(hits),chunk,check))
        ranked.sort(key=lambda x:(-x[0],x[1]['id']))
        project=[{**copy.deepcopy(c),'applicability_status':'CONFIRMED','condition_check':check,'project_lexical_overlap':score,'project_retrieval_version':SCHEMA} for score,c,check in ranked]
        result=copy.deepcopy(base);result['evidence']=(project+base['evidence'])[:top_k]
        if result['evidence']:result['status']='MATCHED'
        result['project_retrieval']={'version':SCHEMA,'query':query,'matched_ids':[c['id'] for c in project],'private_scenario_access':False}
        result['source_policy']='OEM verbatim preserved; separate declared project simulation handbook'
        return result
    def close(self):self.oem.close()
