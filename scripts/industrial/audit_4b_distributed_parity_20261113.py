"""Two updates of the actual 4B base: official FSDP2/SP2 versus SP1.

Short real train inputs isolate distributed numerical correctness; the separate
49K/21-update evidence measures length and stability. No diagnostic checkpoint
may initialize formal SFT.
"""
import argparse,json,os,re,shutil,subprocess,sys
from pathlib import Path
import yaml
from local_4b_identity import sha,ROOT

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--data',required=True);p.add_argument('--selection-plan');p.add_argument('--fp32-reduction',action='store_true');p.add_argument('--fp32-parameters',action='store_true');p.add_argument('--optimizer-eps',type=float);a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
 import pandas as pd
 import torch
 from transformers import AutoTokenizer
 tokenizer=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
 rows=list(map(json.loads,Path(a.data).read_text().splitlines()))
 if a.selection_plan:
  old=json.loads(Path(a.selection_plan).read_text());assert old['data_sha256']==sha(a.data);selected=old['source_rows_0based'];lengths={i:len(tokenizer.apply_chat_template(rows[i]['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False)) for i in selected};assert [lengths[i] for i in selected]==old['lengths']
 else:
  lengths=[len(tokenizer.apply_chat_template(r['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False)) for r in rows];selected=sorted(range(len(rows)),key=lambda i:(lengths[i],i))[:4]
 pd.DataFrame([{'messages':rows[i]['messages']+[{'role':'assistant','content':rows[i]['completion']}],'enable_thinking':False} for i in selected]).to_parquet(out/'train.parquet',index=False)
 profile=ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json';config=json.loads(Path('/opt/data/private/industrial-models/Qwen3-4B/config.json').read_text());config.update(json.loads(profile.read_text())['model_overrides']);hf=out/'hf_config';hf.mkdir();(hf/'config.json').write_text(json.dumps(config))
 formal=ROOT/'configs/industrial/verl_4b_formal_unaccepted.yaml';cfg=yaml.safe_load(formal.read_text());cfg['model']['external_lib']='parity_4b_integration_20261113';cfg['optim'].update(optimizer_impl='parity_4b_capture_20261113',optimizer='CaptureAdamW');cfg['model']['hf_config_path']=str(hf)
 if a.fp32_parameters:cfg['engine']['model_dtype']='float32';cfg['model']['external_lib']='parity_4b_fp32_parameters_20261113'
 if a.optimizer_eps is not None:
  assert 0<a.optimizer_eps<1
  cfg['optim']['override_optimizer_config']={'eps':a.optimizer_eps}
 # Parameter and update tensors are captured directly; this parity diagnostic
 # needs only optimizer/extra checkpoint output, not another copy of the base.
 cfg.setdefault('checkpoint',{})['save_contents']=['optimizer','extra']
 cfg['trainer'].update(total_training_steps=2,save_freq=2,experiment_name='4b_distributed_parity_diagnostic_only')
 (out/'parity.yaml').write_text(yaml.safe_dump(cfg,sort_keys=False))
 limits={'loss_abs':0.03,'grad_norm_relative':0.08,'gradient_max_abs':0.002,'gradient_relative_l2':0.08,'optimizer_master_max_abs':0.00003}
 files=[Path(__file__),formal,profile,ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',ROOT/'src/industrial_agent/training/verl_sft_compat.py',ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py']+[Path(__file__).with_name(n) for n in ['parity_4b_capture_20261113.py','parity_4b_integration_20261113.py','parity_4b_entry_20261113.py','parity_4b_fp32_parameters_20261113.py']]
 snapshot=out/'source_snapshot';snapshot.mkdir()
 for f in files:
  dst=snapshot/f.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,dst);assert sha(dst)==sha(f)
 plan={'status':'frozen_before_updates','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e','data_sha256':sha(a.data),'source_rows_0based':selected,'lengths':[lengths[i] for i in selected],'thresholds':limits,'steps':2,'reference':'SP1 single rank; SP2 two ranks uses production integration unchanged; seed73','configuration_differences':'Only diagnostic capture optimizer subclass, reference SP1 metadata adapter, two-step duration and diagnostic output paths. Same BF16 base/LoRA q/v rank8alpha16, FP32MasterAdamW, LR1e-4, clip1, dynamic batching and YaRN context.','source_sha256':{str(f):sha(f) for f in files},'formal_sft':False}
 plan['fp32_matmul_reduction_diagnostic']=a.fp32_reduction
 plan['fp32_parameter_storage_diagnostic']=a.fp32_parameters
 plan['optimizer_epsilon_diagnostic']=a.optimizer_eps
 plan['checkpoint_output_only_difference']='optimizer and extra; all parameters/gradients/updates directly captured at optimizer step'
 plan['configuration_differences']+=' Explicit numerical diagnostic flags below override storage, reduction or epsilon only when nondefault; these require fresh long-run validation if selected.'
 (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
 for sp in [1,2]:
  for f in files:assert sha(f)==plan['source_sha256'][str(f)],'diagnostic source changed after freeze'
  command=[sys.executable,'-m','torch.distributed.run','--standalone',f'--nproc_per_node={sp}',str(snapshot/'scripts/industrial/parity_4b_entry_20261113.py'),'--config-path',str(out),'--config-name','parity',f'engine.ulysses_sequence_parallel_size={sp}','data.train_files='+str(out/'train.parquet'),'trainer.default_local_dir='+str(out/f'sp{sp}/checkpoints')]
  env={**os.environ,'CUDA_VISIBLE_DEVICES':'1' if sp==1 else '0,1','PYTHONPATH':str(ROOT/'src')+':'+str(ROOT/'scripts/industrial'),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','WANDB_MODE':'disabled','UCX_VFS_ENABLE':'n','FLASH_ATTENTION_DETERMINISTIC':'1','CUBLAS_WORKSPACE_CONFIG':':4096:8','PARITY_CAPTURE_DIR':str(out/f'capture_sp{sp}')}
  if a.fp32_reduction:env['PARITY_FP32_REDUCTION']='1'
  env['PYTHONPATH']=str(snapshot/'src')+':'+str(snapshot/'scripts/industrial')+':'+env['PYTHONPATH']
  (out/f'launch_sp{sp}.json').write_text(json.dumps({'command':command,'capture':env['PARITY_CAPTURE_DIR']},indent=2))
  with (out/f'sp{sp}.log').open('x') as log:subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
  print(json.dumps({'completed_sp':sp}),flush=True)
 results=[]
 def scalar(log,key):return [float(x) for x in re.findall(r'train/'+key+r':([\deE.+-]+)',log)]
 logs=[(out/f'sp{sp}.log').read_text() for sp in [1,2]];loss=[scalar(log,'loss') for log in logs];norm=[scalar(log,'grad_norm') for log in logs];assert all(len(x)==2 for x in loss+norm)
 for step in [1,2]:
  one=torch.load(out/f'capture_sp1/step{step}_rank0.pt',weights_only=False);a0=torch.load(out/f'capture_sp2/step{step}_rank0.pt',weights_only=False);a1=torch.load(out/f'capture_sp2/step{step}_rank1.pt',weights_only=False)
  values={k:[[],[]] for k in ['initial','gradient','updated','master','exp_avg','exp_avg_sq']}
  for x,y,z in zip(one,a0,a1,strict=True):
   assert x['shape']==y['shape']==z['shape'] and y['placement']==z['placement']==['S(0)']
   for key in values:
    reference=x[key].reshape(-1);distributed=torch.cat([y[key],z[key]],dim=0)[:x['shape'][0]].reshape(-1);assert reference.shape==distributed.shape
    values[key][0].append(reference);values[key][1].append(distributed)
  values={k:[torch.cat(v[0]),torch.cat(v[1])] for k,v in values.items()};x,y=values['gradient'];err=x-y
  if step==1:assert torch.equal(*values['initial']),'initial LoRA differs before distributed comparison'
  r={'step':step,'parameters':len(one),'loss':[x[step-1] for x in loss],'loss_abs':abs(loss[0][step-1]-loss[1][step-1]),'grad_norm':[x[step-1] for x in norm],'grad_norm_relative':abs(norm[0][step-1]-norm[1][step-1])/max(abs(norm[0][step-1]),1e-12),'gradient_max_abs':err.abs().max().item(),'gradient_relative_l2':(err.norm()/x.norm()).item(),'optimizer_master_max_abs':(values['master'][0]-values['master'][1]).abs().max().item(),'all_captures_finite':all(torch.isfinite(v).all().item() for pair in values.values() for v in pair)}
  r['passed']=r['all_captures_finite'] and all(r[k]<=v for k,v in limits.items());results.append(r)
 result={'status':'passed' if all(r['passed'] for r in results) else 'failed_fixed_thresholds','results':results,'plan_sha256':sha(out/'plan.json'),'captured_gradients':'actual optimizer-step inputs after production clipping; unclipped norms compared separately','formal_training':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
if __name__=='__main__':main()
