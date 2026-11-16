"""Actual 4B/SP2 optimizer update on an odd real tail, then fresh-process resume."""
import argparse,json,os,re,shutil,subprocess,sys
from pathlib import Path
import yaml
from local_4b_identity import sha,ROOT

def main():
 p=argparse.ArgumentParser();p.add_argument('--selection-plan',required=True);p.add_argument('--data',required=True);p.add_argument('--output',required=True);p.add_argument('--numeric-profile',action='store_true');a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
 import pandas as pd
 import torch
 source=json.loads(Path(a.selection_plan).read_text());assert source['data_sha256']==sha(a.data);selected=source['source_rows_0based'][:3];rows=list(map(json.loads,Path(a.data).read_text().splitlines()))
 pd.DataFrame([{'messages':rows[i]['messages']+[{'role':'assistant','content':rows[i]['completion']}],'enable_thinking':False} for i in selected]).to_parquet(out/'train.parquet',index=False)
 profile=ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json';hf=out/'hf_config';hf.mkdir();content=json.loads(Path('/opt/data/private/industrial-models/Qwen3-4B/config.json').read_text());content.update(json.loads(profile.read_text())['model_overrides']);(hf/'config.json').write_text(json.dumps(content))
 formal=ROOT/('configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml' if a.numeric_profile else 'configs/industrial/verl_4b_formal_unaccepted.yaml');cfg=yaml.safe_load(formal.read_text());cfg['model']['external_lib']='parity_4b_integration_20261113';cfg['model']['hf_config_path']=str(hf);cfg['optim'].update(optimizer_impl='parity_4b_capture_20261113',optimizer='CaptureAdamW');cfg['trainer'].update(total_training_steps=2,save_freq=1,experiment_name='4b_real_odd_tail_diagnostic_only');(out/'tail.yaml').write_text(yaml.safe_dump(cfg,sort_keys=False))
 files=[Path(__file__),ROOT/'src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py',formal,profile,ROOT/'src/industrial_agent/training/verl_data.py',ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py']+[Path(__file__).with_name(n) for n in ['parity_4b_capture_20261113.py','parity_4b_integration_20261113.py','parity_4b_entry_20261113.py']]
 plan={'status':'frozen_before_updates','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e','rows_0based':selected,'data_sha256':sha(a.data),'expected_batches':[2,1],'continuous_updates':2,'resume_from_step':1,'thresholds':{'loss_abs':0.0,'adapter_abs':0.0,'optimizer_abs':0.0},'source_sha256':{str(f):sha(f) for f in files},'formal_sft':False,'base_checkpoint_must_not_initialize_sft':True,'numeric_profile':a.numeric_profile};(out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
 snapshot=out/'source_snapshot';snapshot.mkdir()
 for f in files:
  dst=snapshot/f.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,dst)
 for mode in ['continuous','resume']:
  for f in files:assert sha(f)==plan['source_sha256'][str(f)]
  command=[sys.executable,'-m','torch.distributed.run','--standalone','--nproc_per_node=2',str(snapshot/'scripts/industrial/parity_4b_entry_20261113.py'),'--config-path',str(out),'--config-name','tail','data.train_files='+str(out/'train.parquet'),'trainer.default_local_dir='+str(out/mode/'checkpoints')]
  if mode=='resume':command+=['trainer.resume_mode=resume_path','trainer.resume_from_path='+str(out/'continuous/checkpoints/global_step_1')]
  env={**os.environ,'CUDA_VISIBLE_DEVICES':'0,1','PYTHONPATH':str(ROOT/'src')+':'+str(ROOT/'scripts/industrial'),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','WANDB_MODE':'disabled','UCX_VFS_ENABLE':'n','FLASH_ATTENTION_DETERMINISTIC':'1','CUBLAS_WORKSPACE_CONFIG':':4096:8','PARITY_CAPTURE_DIR':str(out/(mode+'_capture')),'PARITY_NO_DROP':'1'}
  if a.numeric_profile:env['PARITY_FP32_REDUCTION']='1'
  env['PYTHONPATH']=str(snapshot/'src')+':'+str(snapshot/'scripts/industrial')+':'+env['PYTHONPATH']
  (out/(mode+'_launch.json')).write_text(json.dumps({'command':command},indent=2))
  with (out/(mode+'.log')).open('x') as log:subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
  print(json.dumps({'completed':mode}),flush=True)
 diffs=[]
 for rank in [0,1]:
  x=torch.load(out/f'continuous_capture/step2_rank{rank}.pt',weights_only=False);y=torch.load(out/f'resume_capture/step1_rank{rank}.pt',weights_only=False)
  for left,right in zip(x,y,strict=True):
   for key in ['gradient','updated','master','exp_avg','exp_avg_sq']:assert torch.equal(left[key],right[key]),(rank,key)
  full=torch.load(out/f'continuous_capture/forward1_rank{rank}.pt',weights_only=False);tail=torch.load(out/f'continuous_capture/forward2_rank{rank}.pt',weights_only=False);resumed=torch.load(out/f'resume_capture/forward1_rank{rank}.pt',weights_only=False)
  assert len(full['offsets'])==3 and len(tail['offsets'])==len(resumed['offsets'])==2
  for key in ['input_ids','loss_mask','position_ids','offsets','log_probs']:assert torch.equal(tail[key],resumed[key])
  diffs.append({'rank':rank,'adapter_parameters':len(x),'all_optimizer_tensors_exact':True,'tail_inputs_and_logps_exact':True})
 logs=[(out/(mode+'.log')).read_text() for mode in ['continuous','resume']];metrics=[re.findall(r'step:(\d+) - train/loss:([\deE.+-]+) - train/grad_norm:([\deE.+-]+)',log) for log in logs];assert [x[0] for x in metrics[0]]==['1','2'] and [x[0] for x in metrics[1]]==['2'] and metrics[0][-1]==metrics[1][-1]
 report={'status':'passed','model':'Qwen/Qwen3-4B','revision':plan['revision'],'data_sha256':plan['data_sha256'],'plan_sha256':sha(out/'plan.json'),'actual_batch_sizes':[2,1],'new_process_resume_exact':True,'ranks':diffs,'metrics':metrics,'formal_training':False};(out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
