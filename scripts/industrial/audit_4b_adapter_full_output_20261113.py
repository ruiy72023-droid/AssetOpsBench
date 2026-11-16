"""Actual 4B+LoRA generation capacity at the exact 49K context boundary.

Forced output ignores EOS only for this capacity diagnostic. Generated tokens
are never training data, task predictions or a semantic quality measurement.
"""
import argparse,copy,json,os,time
from pathlib import Path
from local_4b_identity import MODEL,REVISION,sha,verify,ROOT,version

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--data',required=True);p.add_argument('--profile',required=True);p.add_argument('--adapter',required=True);a=p.parse_args()
 out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False);profile=json.loads(Path(a.profile).read_text())
 plan={'status':'frozen_before_model_load','model':'Qwen/Qwen3-4B','revision':REVISION,'profile_sha256':sha(a.profile),'data_sha256':sha(a.data),'prompt_tokens':profile['context']-profile['output_reserve'],'generated_tokens':profile['output_reserve'],'ignore_eos_for_capacity_only':True,'no_training':True,'script_sha256':sha(__file__),'identity_source_sha256':sha(Path(__file__).with_name('local_4b_identity.py'))}
 adapter=Path(a.adapter).resolve();ac=json.loads((adapter/'adapter_config.json').read_text());assert ac['r']==8 and ac['lora_alpha']==16 and set(ac['target_modules'])=={'q_proj','v_proj'}
 assert ac['base_model_name_or_path']==str(MODEL) and ac['revision']==REVISION
 plan.update(adapter=str(adapter),adapter_files={str(p):sha(p) for p in adapter.glob('adapter*') if p.is_file()},adapter_policy_version=version(adapter),source_base_auditor_sha256=sha(Path(__file__).with_name('audit_4b_full_reserved_output_20261113.py')))
 (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n');(out/'driver_source.py').write_bytes(Path(__file__).read_bytes())
 files=verify(MODEL)
 import torch
 from transformers import AutoConfig,AutoTokenizer,AutoModelForCausalLM
 torch.set_num_threads(4);torch.manual_seed(73)
 tokenizer=AutoTokenizer.from_pretrained(MODEL,local_files_only=True);config=AutoConfig.from_pretrained(MODEL,local_files_only=True)
 for k,v in profile['model_overrides'].items():setattr(config,k,v)
 rows=list(map(json.loads,Path(a.data).read_text().splitlines()));lengths=[len(tokenizer.apply_chat_template(r['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False)) for r in rows];index=max(range(len(rows)),key=lengths.__getitem__)
 messages=copy.deepcopy(rows[index]['messages']);extra=plan['prompt_tokens']-lengths[index];assert extra>=0
 messages[0]['content']=tokenizer.pad_token*extra+messages[0]['content']
 ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_tensors='pt',return_dict=False).to('cuda');assert ids.shape[-1]==plan['prompt_tokens']
 model=AutoModelForCausalLM.from_pretrained(MODEL,config=config,torch_dtype=torch.bfloat16,attn_implementation='flash_attention_2',local_files_only=True).to('cuda').eval()
 from peft import PeftModel
 model=PeftModel.from_pretrained(model,str(adapter),is_trainable=False,autocast_adapter_dtype=False).eval()
 assert all(p.dtype==torch.bfloat16 for p in model.parameters())
 gc=copy.deepcopy(model.generation_config);gc.eos_token_id=[];gc.forced_eos_token_id=None;gc.do_sample=False
 torch.cuda.reset_peak_memory_stats();start=time.monotonic()
 try:
  with torch.inference_mode():generated=model.generate(input_ids=ids,attention_mask=torch.ones_like(ids),generation_config=gc,max_new_tokens=plan['generated_tokens'],min_new_tokens=plan['generated_tokens'],do_sample=False,eos_token_id=[],pad_token_id=tokenizer.pad_token_id,use_cache=True)
  torch.cuda.synchronize();tail=generated[0,ids.shape[-1]:].cpu().tolist();assert len(tail)==plan['generated_tokens'] and generated.shape[-1]==profile['context']
  (out/'capacity_tokens.json').write_text(json.dumps(tail)+'\n')
  report={'status':'passed','model':'Qwen/Qwen3-4B','revision':REVISION,'prompt_tokens':ids.shape[-1],'actual_new_tokens':len(tail),'total_tokens':generated.shape[-1],'source_row_0based':index,'actual_source_prompt_tokens':lengths[index],'synthetic_prefix_tokens':extra,'attention':'flash_attention_2','dtype':'bfloat16','kv_cache':True,'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'seconds':time.monotonic()-start,'eos_ignored_only_for_capacity':True,'semantic_quality_claim':False,'files':files,'adapter':str(adapter),'adapter_files':plan['adapter_files'],'adapter_policy_version':plan['adapter_policy_version'],'actual_lora_rank':8,'actual_lora_alpha':16,'plan_sha256':sha(out/'plan.json'),'output_sha256':sha(out/'capacity_tokens.json')}
 except Exception as error:
  report={'status':'failed','error':type(error).__name__,'reason':str(error),'plan_sha256':sha(out/'plan.json')};raise
 finally:(out/'result.json').write_text(json.dumps(report,indent=2)+'\n')
 print(json.dumps(report))
if __name__=='__main__':main()
