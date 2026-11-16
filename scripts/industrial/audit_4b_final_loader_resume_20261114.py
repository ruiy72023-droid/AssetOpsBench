"""Actual final 4B tokenized rows through the formal stateful no-drop loader."""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from local_4b_identity import sha

class Indexed:
 def __init__(self,data,count):self.data,self.count=data,count
 def __len__(self):return self.count
 def __getitem__(self,i):return i,self.data[i]
class Collator:
 def __init__(self):
  from verl.utils.dataset.dataset_utils import SFTTensorCollator
  self.base=SFTTensorCollator('no_padding')
 def __call__(self,batch):
  result=self.base([item for _,item in batch]);result['_source_indices']=[i for i,_ in batch];return result
def fingerprints(batch):
 result=[]
 for i,ids,mask in zip(batch['_source_indices'],batch['input_ids'].unbind(),batch['loss_mask'].unbind()):
  result.append({'index':i,'tokens_sha256':hashlib.sha256(ids.numpy().tobytes()).hexdigest(),'mask_sha256':hashlib.sha256(mask.numpy().tobytes()).hexdigest()})
 return result
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--data');p.add_argument('--worker',action='store_true');p.add_argument('--odd',action='store_true');p.add_argument('--resume',action='store_true');a=p.parse_args();out=Path(a.output).resolve()
 if not a.worker:
  out.mkdir(parents=True,exist_ok=False)
  plan={'status':'frozen_before_run','data_sha256':sha(a.data),'model':'Qwen/Qwen3-4B','model_revision':'3101254bbe4169895668a0e7653c3fd1f313576e','batch_size':2,'workers':8,'checkpoint_after_batches':17,'source':{str(ROOT/'src/industrial_agent/training/verl_data.py'):sha(ROOT/'src/industrial_agent/training/verl_data.py'),str(Path(__file__)):sha(__file__)},'no_model_training':True}
  (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
  import pandas as pd
  rows=list(map(json.loads,Path(a.data).read_text().splitlines()));count=len(rows);assert count>=40
  odd_count=count if count%2 else count-1
  plan.update(row_count=count,odd_count=odd_count)
  (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
  pd.DataFrame([{'messages':r['messages']+[{'role':'assistant','content':r['completion']}],'enable_thinking':False} for r in rows]).to_parquet(out/'train.parquet',index=False)
  for odd in [False,True]:
   for resume in [False,True]:
    command=[sys.executable,__file__,'--worker','--output',str(out)]+(['--odd'] if odd else [])+(['--resume'] if resume else [])
    subprocess.run(command,check=True)
  reports={name:json.loads((out/(name+'.json')).read_text()) for name in ['full_continuous','full_resume','odd_continuous','odd_resume']}
  for case in ['full','odd']:
   continuous=reports[case+'_continuous'];resumed=reports[case+'_resume'];assert continuous['remaining_batches']==resumed['remaining_batches']
   flat=[x['index'] for batch in continuous['all_batches'] for x in batch];assert sorted(flat)==list(range(odd_count if case=='odd' else count))
  assert len(reports['odd_continuous']['all_batches'][-1])==1
  report={'status':'passed','plan_sha256':sha(out/'plan.json'),'parquet_sha256':sha(out/'train.parquet'),'all_final_rows_seen_exactly_once':True,'new_process_resume_same_indices_tokens_and_masks':True,'odd_tail_size':1,'formal_batch_size':2,'workers':8,'row_counts':[count,odd_count],'model_training':False,'reports':{name:sha(out/(name+'.json')) for name in reports}}
  (out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report));return
 import torch
 from transformers import AutoTokenizer
 from omegaconf import OmegaConf
 from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset
 from industrial_agent.training.verl_data import no_drop_loader
 tokenizer=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
 dataset=MultiTurnSFTDataset(str(out/'train.parquet'),tokenizer,OmegaConf.create({'max_length':49152,'truncation':'error','pad_mode':'no_padding'}))
 plan=json.loads((out/'plan.json').read_text())
 sampler,loader=no_drop_loader(Indexed(dataset,plan['odd_count'] if a.odd else plan['row_count']),2,Collator(),num_workers=8,pin_memory=True,pin_memory_device='cuda');sampler.set_epoch(0)
 prefix='odd' if a.odd else 'full';state_path=out/(prefix+'_loader_state.pt');batches=[];remaining=[]
 if a.resume:loader.load_state_dict(torch.load(state_path,weights_only=False,map_location='cpu'))
 for step,batch in enumerate(loader,1):
  fp=fingerprints(batch);batches.append(fp)
  if a.resume or step>17:remaining.append(fp)
  if not a.resume and step==17:torch.save(loader.state_dict(),state_path)
 target=out/(prefix+('_resume' if a.resume else '_continuous')+'.json');target.write_text(json.dumps({'all_batches':batches,'remaining_batches':remaining})+'\n')
if __name__=='__main__':main()
