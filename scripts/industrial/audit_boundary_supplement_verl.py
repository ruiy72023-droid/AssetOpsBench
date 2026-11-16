"""Run the official 4B Verl loader on a supplement without training or truncation."""
import argparse,hashlib,json,tempfile
from pathlib import Path
import pandas as pd
from transformers import AutoTokenizer
from omegaconf import OmegaConf
from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset

def main():
 p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--output',required=True);p.add_argument('--output-reserve',type=int,default=1024);a=p.parse_args();data=Path(a.data);out=Path(a.output)
 if not 1<=a.output_reserve<49152:raise ValueError('invalid output reserve')
 if out.exists():raise ValueError('output already exists')
 rows=[json.loads(l) for l in data.read_text().splitlines()]
 t=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
 with tempfile.TemporaryDirectory(prefix='boundary_verl_audit_') as tmp:
  parquet=Path(tmp)/'data.parquet'
  pd.DataFrame([{'messages':r['messages']+[{'role':'assistant','content':r['completion']}],'enable_thinking':False} for r in rows]).to_parquet(parquet,index=False)
  ds=MultiTurnSFTDataset(str(parquet),t,OmegaConf.create({'max_length':49152,'truncation':'error','pad_mode':'no_padding'}));lengths=[];prompts=[];actions=[]
  for i,r in enumerate(rows):
   if r['split']!='train' or any(m['role']=='assistant' for m in r['messages']):raise ValueError('invalid split or prompt')
   item=ds[i];ids=item['input_ids'].tolist();mask=item['loss_mask'].tolist();prompt=t.apply_chat_template(r['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False);expected=t.encode(r['completion'],add_special_tokens=False)+[t.eos_token_id]
   if ids[:len(prompt)]!=prompt or any(mask[:len(prompt)]):raise ValueError('prompt mask mismatch')
   if ids[len(prompt):len(prompt)+len(expected)]!=expected or not all(mask[len(prompt):len(prompt)+len(expected)]):raise ValueError('action mask mismatch')
   # Qwen's official template appends a newline after im_end. Verl supervises
   # that template terminator as well; prove its exact identity, not just a prefix.
   suffix=t.encode('\n',add_special_tokens=False)
   if ids!=prompt+expected+suffix or [token for token,supervised in zip(ids,mask) if supervised]!=expected+suffix:raise ValueError('unexpected supervised tokens')
   if len(prompt)+a.output_reserve>49152:raise ValueError('output reserve overflow')
   lengths.append(len(ids));prompts.append(len(prompt));actions.append(len(expected))
  import inspect
  loader=Path(inspect.getfile(MultiTurnSFTDataset));model=Path('/opt/data/private/industrial-models/Qwen3-4B')
  report={'scope':'exact input file format audit only; semantic acceptance is separate','rows':len(rows),'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'model':'Qwen/Qwen3-4B','model_revision':'3101254bbe4169895668a0e7653c3fd1f313576e','max_length':max(lengths),'max_prompt_length':max(prompts),'max_action_including_eos':max(actions),'prompt_and_action_mask_verified':True,'only_action_eos_and_official_newline_supervised':True,'official_supervised_suffix_tokens':suffix,'truncation':False,'output_reserve':a.output_reserve,'accepted_for_training':False,'auditor_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'official_loader':str(loader),'official_loader_sha256':hashlib.sha256(loader.read_bytes()).hexdigest(),'tokenizer_files':{str(model/name):hashlib.sha256((model/name).read_bytes()).hexdigest() for name in ['tokenizer.json','tokenizer_config.json']}}
  with out.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
  print(json.dumps(report))
if __name__=='__main__':main()
