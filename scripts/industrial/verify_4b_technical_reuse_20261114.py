"""Verify existing actual-4B evidence and unchanged mathematics; no model run."""
import argparse,hashlib,json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial'
cache={}
def sha(path):
 p=Path(path).resolve()
 if p not in cache:
  h=hashlib.sha256()
  with p.open('rb') as stream:
   for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
  cache[p]=h.hexdigest()
 return cache[p]
def read(path):return json.loads(Path(path).read_text())
def main(out):
 out.mkdir(parents=True,exist_ok=False);checked={}
 names=['qwen3_4b_numeric_stability_20261113','qwen3_4b_numeric_tail_20261113','qwen3_4b_frozen_gradient_20261113','qwen3_4b_base_full_output4096_20261113','qwen3_4b_adapter_full_output4096_20261113']
 for name in names:
  directory=BASE/name;result=read(directory/'result.json');plan=read(directory/'plan.json')
  assert result['status']=='passed' and result['model']=='Qwen/Qwen3-4B' and result['revision']=='3101254bbe4169895668a0e7653c3fd1f313576e'
  assert result['plan_sha256']==sha(directory/'plan.json')
  for path,h in plan.get('source_sha256',{}).items():assert sha(path)==h,path
  for field in ['files','adapter_files']:
   for path,h in result.get(field,{}).items():assert sha(path)==h,path
  for rank in result.get('ranks',[]):
   for path,h in rank.get('native_checkpoint_files',{}).items():assert sha(path)==h,path
  if name.endswith('stability_20261113'):
   assert result['context']==49152 and result['stability_updates']>=21 and result['actual_distinct_source_rows']==42
   assert result['new_process_resume_exact'] and result['all_losses_and_norms_finite']
   assert all(math.isfinite(float(x)) for row in result['continuous_metrics'] for x in row)
   assert plan['gradient_report_sha256']==sha(plan['gradient_report'])
  elif name.endswith('tail_20261113'):
   assert result['actual_batch_sizes']==[2,1] and result['new_process_resume_exact']
  elif name.endswith('gradient_20261113'):
   assert len(result['results'])==5 and all(x['passed'] and x['all_finite'] and x['actual_inputs_masks_positions_labels_exact'] and x['parameters_identical_and_frozen'] for x in result['results'])
  else:
   assert result['prompt_tokens']==45056 and result['actual_new_tokens']==4096 and result['total_tokens']==49152
   if result.get('adapter'):assert result['actual_lora_rank']==8 and result['actual_lora_alpha']==16
  checked[name]={'path':str(directory/'result.json'),'sha256':sha(directory/'result.json'),'plan_sha256':sha(directory/'plan.json')}
 old=read(ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json');new=read(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json')
 assert old['context']==new['context']==49152 and new['output_reserve']==4096 and old['model_overrides']==new['model_overrides']
 result={'status':'existing_4b_evidence_verified_final_file_checks_pending','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e','context':49152,'output_reserve':4096,'evidence':checked,'files_verified':{str(p):h for p,h in cache.items()},'training_math_unchanged':True,'historical_free_running_parity_failures_retained':True,'parity_scope':'Five frozen-identical-parameter gradient batches; no optimizer-update agreement assertion across diverged trajectories. Actual continuous/new-process resumed optimizer state exactness is separately verified.','final_merged_format_and_loader_checks':'required_after_data_acceptance','formal_sft_activated':False,'dev42_started':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'status':result['status'],'verified_files':len(cache)}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('output',type=Path);a=p.parse_args();main(a.output.resolve())
