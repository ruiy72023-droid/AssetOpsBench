"""Bind the actual retrieval worker, profile, corpus and pinned model inputs."""
import json,os
from pathlib import Path
from local_4b_identity import ROOT,sha

def inputs():
    profile=Path(os.getenv('INDUSTRIAL_RAG_CONFIG',ROOT/'configs/industrial/rag_v2.json')).resolve()
    data=json.loads(profile.read_text());assert data['schema']=='industrial_rag_v2'
    corpus=Path(data['corpus']).resolve();assert sha(corpus)==data['corpus_sha256']
    files={str(p):sha(p) for p in [profile,corpus,Path(__file__).resolve(),ROOT/'scripts/industrial/rag_worker.py']}
    versions={};unused_missing={}
    for name,key,revision in [('Qwen3-Embedding-0.6B','embedding','97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3'),
                              ('Qwen3-Reranker-0.6B','reranker','e61197ed45024b0ed8a2d74b80b4d909f1255473')]:
        manifest=Path('/opt/industrial-models/download_manifests')/(name+'.json')
        model=Path('/opt/industrial-models')/name;document=json.loads(manifest.read_text());assert document['revision']==revision
        files[str(manifest)]=sha(manifest);versions[key]=revision
        required={'config.json','model.safetensors','tokenizer.json','tokenizer_config.json','merges.txt','vocab.json'}
        assert required.issubset({item['name'] for item in document['files']})
        unused_missing[name]=[]
        for item in document['files']:
            path=model/item['name'];assert path.resolve().is_relative_to(model.resolve())
            if not path.exists():
                assert item['name'] not in required,'missing runtime model input: '+item['name']
                # QwenRetrieval uses AutoModel and explicit pooling/logit
                # scoring, not the optional SentenceTransformers modules.
                unused_missing[name].append(item['name'])
                continue
            digest=sha(path)
            if item.get('sha256'):assert digest==item['sha256']
            files[str(path)]=digest
    return {'files':files,'profile_path':str(profile),'corpus_sha256':data['corpus_sha256'],'models':versions,'unused_optional_files_not_installed':unused_missing}

if __name__=='__main__':
    result=inputs();print(json.dumps({'status':'verified','files':len(result['files']),'profile_path':result['profile_path'],'corpus_sha256':result['corpus_sha256'],'models':result['models']}))
