"""Revalidate, map and reuse the existing actual 4B 49K/21-step evidence."""
import argparse,ast,hashlib,json,math,re,sys
from pathlib import Path
from local_4b_identity import sha,ROOT

def definitions(path,names):
 source=Path(path).read_text();tree=ast.parse(source)
 return {node.name:ast.dump(node,include_attributes=False) for node in tree.body if isinstance(node,(ast.ClassDef,ast.FunctionDef)) and node.name in names}
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
 old=ROOT/'artifacts/industrial/qwen3_4b_fp32master_candidate_20261112';import yaml
 oldcfg=yaml.safe_load((old/'verl_4b_master_diag.yaml').read_text());newcfg=yaml.safe_load((ROOT/'configs/industrial/verl_4b_formal_unaccepted.yaml').read_text())
 for section,keys in {'model':['lora_rank','lora_alpha','target_modules','enable_gradient_checkpointing','use_remove_padding','use_fused_kernels','override_config','fused_kernel_options'],'engine':['strategy','model_dtype','dtype','ulysses_sequence_parallel_size','use_torch_compile'],'optim':['lr','lr_scheduler_type','clip_grad'],'data':['train_batch_size','micro_batch_size_per_gpu','use_dynamic_bsz','pad_mode','truncation']}.items():
  for k in keys:assert oldcfg[section][k]==newcfg[section][k],(section,k)
 weights=json.loads((ROOT/'artifacts/industrial/qwen3_4b_diagnostic_20261111/official_weight_manifest.json').read_text())['weights']
 for name,item in weights.items():
  for model in [oldcfg['model']['path'],newcfg['model']['path']]:assert sha(Path(model)/name)==item['sha256']
 (out/'verified_model_copies.json').write_text(json.dumps({'weights':weights,'paths':[oldcfg['model']['path'],newcfg['model']['path']],'both_copies_rehashed':True},indent=2)+'\n')
 assert definitions(old/'industrial_4b_bf16_diag.py',['_bf16_lora','_sp_inputs'])==definitions(ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',['_bf16_lora','_sp_inputs'])
 assert definitions(old/'experimental_master_adamw.py',['FP32MasterAdamW'])==definitions(ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py',['FP32MasterAdamW'])
 continuous=Path('/opt/industrial-training/verl_4b_fp32master_long_20261112');launch=json.loads((continuous/'launch.json').read_text());command=launch['command'];assert 'data.max_length=49152' in command and 'data.max_token_len_per_gpu=24576' in command
 original_profile=json.loads((ROOT/'configs/industrial/verl_4b_context_candidate_20261111.json').read_text());newprofile=json.loads((ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json').read_text());assert original_profile['model_overrides']==newprofile['model_overrides'] and original_profile['context']==newprofile['context']==49152
 log=Path('/opt/industrial-training/verl_4b_fp32master_long_20261112.log');text=log.read_text();metrics=[(int(s),float(loss),float(norm)) for s,loss,norm in re.findall(r'step:(\d+) - train/loss:([\deE.+-]+) - train/grad_norm:([\deE.+-]+)',text)]
 assert [x[0] for x in metrics]==list(range(1,22)) and all(math.isfinite(x) for row in metrics for x in row)
 comp=json.loads((old/'long_resume_comparison.json').read_text());assert comp['status']=='passed_fixed_tolerances' and comp['loss_difference']==0 and all(x['pass'] and x['adapter_exact'] and x['optimizer_max_abs_difference']==0 for x in comp['ranks'])
 files={str(log):sha(log),str(continuous/'launch.json'):sha(continuous/'launch.json')}
 backup=old/'long_checkpoint_backup'
 for name in ['manifest.json','resume_manifest.json']:
  manifest=json.loads((backup/name).read_text());assert manifest.get('status')=='verified' or manifest.get('passed') is True
  for entry in manifest['files']:
   q=backup/entry['path'] if name=='manifest.json' else Path(manifest['backup'])/entry['path']
   if 'bytes' in entry:assert q.stat().st_size==entry['bytes']
   assert sha(q)==entry['sha256'],q
   if 'backup_sha256' in entry:assert entry['backup_sha256']==entry['sha256']
   files[str(q)]=entry['sha256']
  files[str(backup/name)]=sha(backup/name)
 import torch
 optimizer_states=[]
 for q in backup.glob('*/global_step_21/optim_world_size_2_rank_*.pt'):
  payload=torch.load(q,map_location='cpu',weights_only=False)
  def visit(v):
   if isinstance(v,dict):
    if {'master','exp_avg','exp_avg_sq'}.issubset(v):
     for key in ['master','exp_avg','exp_avg_sq']:
      t=v[key];t=t.to_local() if hasattr(t,'to_local') else t;assert t.dtype==torch.float32 and torch.isfinite(t).all();optimizer_states.append(key)
    for x in v.values():visit(x)
   elif isinstance(v,(tuple,list)):
    for x in v:visit(x)
  visit(payload)
 assert optimizer_states
 for q in [old/'long_resume_comparison.json',old/'long_stability_plan.json',old/'industrial_4b_bf16_diag.py',old/'experimental_master_adamw.py',ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py']:files[str(q)]=sha(q)
 report={'status':'passed_reused_actual_4b_evidence','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e','context':49152,'stability_updates':21,'all_losses_and_unclipped_norms_finite':True,'step21_continuous_vs_new_process_resume_exact':True,'fp32_master_and_moments_finite':True,'optimizer_tensor_fields_checked':len(optimizer_states),'production_integration_and_optimizer_AST_equivalent':True,'configuration_differences':{'path':'original local model cache and persistent model copy; all three shards rehashed against same pinned official manifest','names':'artifact modules mapped to repo-local modules; function/class AST identical','duration':'21 diagnostic updates versus two formal epochs','loader':'real final-row ordering separately verified; historical identical-repeat evidence does not certify it','output_reserve':'1024 -> 2048 inference reserve; training/RoPE math unchanged; actual full-output capacity separately measured'},'metrics':metrics,'frozen_files':files,'diagnostic_checkpoint_must_not_initialize_sft':True}
 (out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['status','stability_updates','optimizer_tensor_fields_checked']}))
if __name__=='__main__':main()
