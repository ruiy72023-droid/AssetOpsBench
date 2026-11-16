"""Pinned Qwen3 last-token embeddings and causal yes/no reranking."""
import hashlib
import json
from pathlib import Path
import numpy as np
import torch
from transformers import AutoModel,AutoModelForCausalLM,AutoTokenizer


class QwenRetrieval:
    def __init__(self,root='/opt/industrial-models',*,device='cpu',batch_size=4):
        if device not in {'cpu','cuda:0'}:raise ValueError('explicit CPU or allocated GPU required')
        torch.set_num_threads(4);self.device=device;self.batch_size=batch_size;self.index={}
        self.version={'embedding':'97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3','reranker':'e61197ed45024b0ed8a2d74b80b4d909f1255473',
            'dimensions':1024,'pooling':'last_token','normalize':True,'dtype':'float32' if device=='cpu' else 'bfloat16','query_instruction':'Retrieve applicable chiller manual passages that answer the maintenance question.',
            'reranker_template':'official_causal_yes_no','max_tokens':8192,'device':device}
        dtype=torch.float32 if device=='cpu' else torch.bfloat16
        for name,rev in [('Qwen3-Embedding-0.6B',self.version['embedding']),('Qwen3-Reranker-0.6B',self.version['reranker'])]:
            manifest=json.loads((Path(root)/'download_manifests'/f'{name}.json').read_text())
            if manifest['revision']!=rev:raise ValueError('model revision mismatch')
            for f in manifest['files']:
                if f['name'].endswith('.safetensors'):
                    p=Path(root)/name/f['name'];h=hashlib.sha256()
                    with p.open('rb') as inp:
                        while b:=inp.read(8*1024*1024):h.update(b)
                    if h.hexdigest()!=f['sha256']:raise ValueError('model weight checksum mismatch')
        emb=str(Path(root)/'Qwen3-Embedding-0.6B');rank=str(Path(root)/'Qwen3-Reranker-0.6B')
        self.et=AutoTokenizer.from_pretrained(emb,padding_side='left',local_files_only=True)
        self.em=AutoModel.from_pretrained(emb,dtype=dtype,attn_implementation='sdpa',local_files_only=True).to(device).eval()
        self.rt=AutoTokenizer.from_pretrained(rank,padding_side='left',local_files_only=True)
        self.rm=AutoModelForCausalLM.from_pretrained(rank,dtype=dtype,attn_implementation='sdpa',local_files_only=True).to(device).eval()
        self.prefix='<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
        self.suffix='<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
        self.no=self.rt.convert_tokens_to_ids('no');self.yes=self.rt.convert_tokens_to_ids('yes')

    @torch.inference_mode()
    def encode(self,texts,*,query=False):
        if query:texts=['Instruct: '+self.version['query_instruction']+'\nQuery:'+t for t in texts]
        all_vectors=[]
        for i in range(0,len(texts),self.batch_size):
            batch=self.et(texts[i:i+self.batch_size],padding=True,truncation=False,return_tensors='pt')
            if batch.input_ids.shape[1]>8192:raise ValueError('embedding evidence exceeds capacity; no silent truncation')
            batch=batch.to(self.device);out=self.em(**batch).last_hidden_state[:,-1]
            vec=torch.nn.functional.normalize(out.float(),p=2,dim=1)
            assert vec.shape[1]==1024
            all_vectors.append(vec.cpu().numpy())
        return np.concatenate(all_vectors)

    def similarity(self,query,chunks,corpus_hash):
        key=(corpus_hash,tuple(c['id'] for c in chunks))
        if key not in self.index:
            manifest={'corpus_hash':corpus_hash,'chunk_ids':list(key[1]),'embedding_revision':self.version['embedding'],
                'dimensions':1024,'pooling':'last_token','normalize':True,'document_template':'title+newline+original_text',
                'dtype':self.version['dtype'],'max_tokens':8192}
            cache=Path('/opt/industrial-rag/indexes');cache.mkdir(parents=True,exist_ok=True)
            identity=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
            vectors_path=cache/(identity+'.npy');meta_path=cache/(identity+'.json')
            if meta_path.exists():
                saved=json.loads(meta_path.read_text())
                if saved['manifest']!=manifest or hashlib.sha256(vectors_path.read_bytes()).hexdigest()!=saved['vectors_sha256']:
                    raise ValueError('document index manifest/checksum mismatch')
                vectors=np.load(vectors_path,allow_pickle=False)
            else:
                vectors=self.encode([c['title']+'\n'+c['original_text'] for c in chunks])
                import os,uuid
                temp=cache/(identity+'.'+uuid.uuid4().hex+'.tmp')
                with temp.open('xb') as stream:
                    np.save(stream,vectors,allow_pickle=False);stream.flush();os.fsync(stream.fileno())
                os.replace(temp,vectors_path)
                meta={'manifest':manifest,'vectors_sha256':hashlib.sha256(vectors_path.read_bytes()).hexdigest()}
                temp=cache/(identity+'.'+uuid.uuid4().hex+'.tmp')
                with temp.open('x') as stream:
                    json.dump(meta,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
                os.replace(temp,meta_path)
            if vectors.shape!=(len(chunks),1024) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-4):
                raise ValueError('invalid document vectors')
            self.index[key]=vectors
        scores=self.index[key]@self.encode([query],query=True)[0]
        return {c['id']:float(s) for c,s in zip(chunks,scores,strict=True)}

    @torch.inference_mode()
    def rerank(self,query,chunks):
        scores=[]
        texts=[self.prefix+'<Instruct>: Rank whether the passage answers the chiller maintenance query under its stated conditions.\n<Query>: '+query+'\n<Document>: '+c['title']+'\n'+c['original_text']+self.suffix for c in chunks]
        for i in range(0,len(texts),self.batch_size):
            batch=self.rt(texts[i:i+self.batch_size],padding=True,truncation=False,add_special_tokens=False,return_tensors='pt')
            if batch.input_ids.shape[1]>8192:raise ValueError('reranking unit exceeds capacity; preserve evidence, do not truncate')
            logits=self.rm(**batch.to(self.device),logits_to_keep=1).logits[:,-1].float()
            scores.extend(torch.softmax(logits[:,[self.no,self.yes]],dim=1)[:,1].cpu().tolist())
        return {c['id']:s for c,s in zip(chunks,scores,strict=True)}
