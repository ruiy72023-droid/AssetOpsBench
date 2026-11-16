"""New 49K/21-update native 4B evidence for the changed GEMM accumulation flag.

42 different final train decisions, synthetic unsupervised prefix only, native
checkpoint20 and fresh-process continuation21. Never initializes formal SFT.
"""
import argparse,json,math,os,re,shutil,subprocess,sys
from pathlib import Path
import yaml
from local_4b_identity import sha,ROOT


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--gradient-report',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    out=Path(a.output).resolve();assert not str(out).startswith('/opt/data/private/')
    gradient_path=Path(a.gradient_report).resolve();gradient=json.loads(gradient_path.read_text());assert gradient['status']=='passed'
    gp=json.loads((gradient_path.parent/'plan.json').read_text());assert sha(gradient_path.parent/'plan.json')==gradient['plan_sha256'] and gp['data_sha256']==sha(a.data)
    assert all(r['parameters_identical_and_frozen'] and r['passed'] for r in gradient['results'])
    out.mkdir(parents=True,exist_ok=False)
    import pandas as pd
    import torch
    from transformers import AutoTokenizer
    from omegaconf import OmegaConf
    from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset
    tokenizer=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
    rows=list(map(json.loads,Path(a.data).read_text().splitlines()))
    lengths=[len(tokenizer.apply_chat_template(r['messages']+[{'role':'assistant','content':r['completion']}],tokenize=True,enable_thinking=False)) for r in rows]
    selected=sorted(range(len(rows)),key=lambda i:(-lengths[i],i))[:42];assert len(set(selected))==42
    transformed=[];mapping=[]
    for i in selected:
        r=rows[i];assert r['split']=='train'
        messages=[dict(m) for m in r['messages']]+[{'role':'assistant','content':r['completion']}]
        extra=49152-lengths[i];assert extra>=0
        messages[0]['content']=tokenizer.pad_token*extra+messages[0]['content']
        assert len(tokenizer.apply_chat_template(messages,tokenize=True,enable_thinking=False))==49152
        transformed.append({'messages':messages,'enable_thinking':False,'diagnostic_source_row':i})
        mapping.append({'source_row_0based':i,'source_length':lengths[i],'synthetic_unsupervised_prefix_tokens':extra})
    parquet=out/'train.parquet';pd.DataFrame(transformed).to_parquet(parquet,index=False)
    dataset=MultiTurnSFTDataset(str(parquet),tokenizer,OmegaConf.create({'max_length':49152,'truncation':'error','pad_mode':'no_padding'}))
    audited=[]
    for i,row in enumerate(transformed):
        sample=dataset[i];ids=sample['input_ids'];mask=sample['loss_mask'];prompt=tokenizer.apply_chat_template(row['messages'][:-1],tokenize=True,add_generation_prompt=True,enable_thinking=False)
        expected=tokenizer.encode(row['messages'][-1]['content'],add_special_tokens=False)+[tokenizer.eos_token_id,198]
        assert len(ids)==49152 and ids.tolist()==prompt+expected
        assert not mask[:len(prompt)].any() and mask[len(prompt):].all()
        audited.append({'diagnostic_row':i,'source_row':selected[i],'tokens':len(ids),'supervised':int(mask.sum())})
    (out/'data_audit.json').write_text(json.dumps({'status':'passed','diagnostic_only':True,'data_sha256':sha(a.data),'parquet_sha256':sha(parquet),'all_prefixes_unsupervised':True,'no_action_changes':True,'rows':audited},indent=2)+'\n')
    config_path=ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml'
    cfg=yaml.safe_load(config_path.read_text());profile=ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json'
    hf=out/'hf_config';hf.mkdir();content=json.loads(Path('/opt/data/private/industrial-models/Qwen3-4B/config.json').read_text());content.update(json.loads(profile.read_text())['model_overrides']);(hf/'config.json').write_text(json.dumps(content))
    cfg['model']['hf_config_path']=str(hf);cfg['trainer'].update(total_epochs=1,total_training_steps=21,save_freq=20,max_ckpt_to_keep=2,experiment_name='4b_numeric_49k_stability_diagnostic_only')
    (out/'stability.yaml').write_text(yaml.safe_dump(cfg,sort_keys=False))
    files=[Path(__file__),Path(__file__).with_name('diagnostic_4b_numeric_entry_20261113.py'),config_path,profile,
           ROOT/'src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py',ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',
           ROOT/'src/industrial_agent/training/verl_sft_compat.py',ROOT/'src/industrial_agent/training/verl_data.py',ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py']
    snapshot=out/'source_snapshot';snapshot.mkdir()
    for f in files:
        dst=snapshot/f.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,dst)
    plan={'status':'frozen_before_updates','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e','data_sha256':sha(a.data),
          'context':49152,'continuous_updates':21,'resume_from_step':20,'source_rows':mapping,'gradient_report':str(gradient_path),'gradient_report_sha256':sha(gradient_path),
          'source_sha256':{str(f):sha(f) for f in files},'thresholds':{'loss_abs':0,'adapter_abs':0,'optimizer_abs':0},
          'changes_from_historical_21':'BF16 reduced-precision GEMM reduction and TF32 disabled; 42 distinct final decisions instead of identical repeats; original eps=1e-8 unchanged',
          'diagnostic_only_unsupervised_padding':True,'formal_training':False,'diagnostic_checkpoint_must_not_initialize_sft':True}
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    for mode in ['continuous','resume']:
        for f in files:assert sha(f)==plan['source_sha256'][str(f)]
        command=[sys.executable,'-m','torch.distributed.run','--standalone','--nproc_per_node=2',str(snapshot/'scripts/industrial/diagnostic_4b_numeric_entry_20261113.py'),'--config-path',str(out),'--config-name','stability','data.train_files='+str(parquet),'trainer.default_local_dir='+str(out/mode/'checkpoints')]
        if mode=='resume':command+=['trainer.resume_mode=resume_path','trainer.resume_from_path='+str(out/'continuous/checkpoints/global_step_20')]
        env={**os.environ,'CUDA_VISIBLE_DEVICES':'0,1','PYTHONPATH':str(snapshot/'src')+':'+str(ROOT/'src'),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','WANDB_MODE':'disabled','UCX_VFS_ENABLE':'n','FLASH_ATTENTION_DETERMINISTIC':'1','CUBLAS_WORKSPACE_CONFIG':':4096:8',
             'INDUSTRIAL_4B_NUMERIC_DIAGNOSTIC_PLAN':str(out/'plan.json'),'INDUSTRIAL_4B_NUMERIC_DIAGNOSTIC_PLAN_SHA':sha(out/'plan.json')}
        (out/(mode+'_launch.json')).write_text(json.dumps({'command':command},indent=2))
        with (out/(mode+'.log')).open('x') as log:subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        print(json.dumps({'completed':mode}),flush=True)
    def metrics(mode):return [(int(s),float(l),float(n)) for s,l,n in re.findall(r'step:(\d+) - train/loss:([\deE.+-]+) - train/grad_norm:([\deE.+-]+)',(out/(mode+'.log')).read_text())]
    continuous=metrics('continuous');resume=metrics('resume');assert [x[0] for x in continuous]==list(range(1,22)) and len(resume)==1 and continuous[-1]==resume[0]
    assert all(math.isfinite(x) for row in continuous+resume for x in row)
    def local(t):return t.to_local() if hasattr(t,'to_local') else t
    results=[];compact=out/'compact_checkpoint_evidence';compact.mkdir()
    for rank in [0,1]:
        checkpoint_dirs=[out/mode/'checkpoints/global_step_21' for mode in ['continuous','resume']]
        model_files=[d/f'model_world_size_2_rank_{rank}.pt' for d in checkpoint_dirs]
        models=[torch.load(f,map_location='cpu',weights_only=False,mmap=True) for f in model_files]
        keys=sorted(k for k in models[0] if 'lora_' in k);assert len(keys)>0 and keys==sorted(k for k in models[1] if 'lora_' in k)
        for k in keys:assert torch.equal(local(models[0][k]),local(models[1][k])) and torch.isfinite(local(models[0][k])).all()
        for mode,model in zip(['continuous','resume'],models):torch.save({k:local(model[k]) for k in keys},compact/f'{mode}_adapter_rank{rank}.pt')
        del models
        optim_files=[d/f'optim_world_size_2_rank_{rank}.pt' for d in checkpoint_dirs]
        opt=[torch.load(f,map_location='cpu',weights_only=False) for f in optim_files]
        assert opt[0]['param_groups']==opt[1]['param_groups'] and opt[0]['state'].keys()==opt[1]['state'].keys()
        fields=0
        for k,state in opt[0]['state'].items():
            assert state.keys()==opt[1]['state'][k].keys()
            for name,value in state.items():
                other=opt[1]['state'][k][name]
                if isinstance(value,torch.Tensor):
                    assert value.dtype==torch.float32 and torch.isfinite(local(value)).all() and torch.equal(local(value),local(other));fields+=1
                else:assert value==other
        for mode,f in zip(['continuous','resume'],optim_files):shutil.copyfile(f,compact/f'{mode}_optimizer_rank{rank}.pt')
        results.append({'rank':rank,'adapter_tensors':len(keys),'optimizer_fp32_tensor_fields':fields,'adapter_and_optimizer_exact':True,
                        'native_checkpoint_files':{str(f):sha(f) for f in model_files+optim_files}})
    devices=[]
    for mode in ['continuous','resume']:
        for line in (out/(mode+'.log')).read_text().splitlines():
            if line.startswith('{"kind": "numeric_diagnostic_device"'):
                item=json.loads(line);assert item['bf16_reduced_precision_reduction'] is False and item['tf32'] is False;devices.append({'mode':mode,**item})
    assert len(devices)==4
    report={'status':'passed','model':plan['model'],'revision':plan['revision'],'context':49152,'stability_updates':21,'actual_distinct_source_rows':42,
            'plan_sha256':sha(out/'plan.json'),'continuous_metrics':continuous,'resume_metrics':resume,'new_process_resume_exact':True,
            'all_losses_and_norms_finite':True,'ranks':results,'devices':devices,'formal_training':False}
    (out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
