"""Distributed gradients at equal weights, with all nine train groups represented.

LR zero holds the actual 4B model fixed between batches. This measures the
gradient computation; optimizer updates and training stability have separate
audits. Previous free-running trajectory failures are not overwritten.
"""
import argparse,json,os,re,shutil,subprocess,sys
from pathlib import Path
import yaml
from local_4b_identity import sha,ROOT


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
    import pandas as pd
    import torch
    from transformers import AutoTokenizer
    rows=list(map(json.loads,Path(a.data).read_text().splitlines()))
    selected=[next(i for i,r in enumerate(rows) if r['group']==group) for group in sorted({r['group'] for r in rows})]
    assert len(selected)==9 and len(rows)==1190
    assert 1170 not in selected;selected.append(1170)
    tokenizer=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
    lengths=[len(tokenizer.apply_chat_template(rows[i]['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False)) for i in selected]
    assert max(lengths)<12000
    pd.DataFrame([{'messages':rows[i]['messages']+[{'role':'assistant','content':rows[i]['completion']}],'enable_thinking':False} for i in selected]).to_parquet(out/'train.parquet',index=False)
    profile=ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json'
    hf=out/'hf_config';hf.mkdir();content=json.loads(Path('/opt/data/private/industrial-models/Qwen3-4B/config.json').read_text());content.update(json.loads(profile.read_text())['model_overrides']);(hf/'config.json').write_text(json.dumps(content))
    formal=ROOT/'configs/industrial/verl_4b_formal_unaccepted.yaml';cfg=yaml.safe_load(formal.read_text())
    cfg['model'].update(external_lib='parity_4b_integration_20261113',hf_config_path=str(hf))
    cfg['optim'].update(lr=0.0,optimizer_impl='parity_4b_capture_20261113',optimizer='CaptureAdamW')
    cfg['trainer'].update(total_training_steps=5,total_epochs=1,save_freq=5,experiment_name='4b_equal_weights_gradient_diagnostic_only')
    cfg['checkpoint']={'save_contents':['optimizer','extra']}
    (out/'gradient.yaml').write_text(yaml.safe_dump(cfg,sort_keys=False))
    files=[Path(__file__),formal,profile,ROOT/'src/industrial_agent/training/verl_4b_sp_candidate.py',ROOT/'src/industrial_agent/training/verl_sft_compat.py',ROOT/'src/industrial_agent/training/fp32_master_adamw_candidate.py']+[Path(__file__).with_name(n) for n in ['parity_4b_capture_20261113.py','parity_4b_integration_20261113.py','parity_4b_entry_20261113.py']]
    snapshot=out/'source_snapshot';snapshot.mkdir()
    for f in files:
        dst=snapshot/f.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,dst);assert sha(dst)==sha(f)
    limits={'loss_abs':0.03,'grad_norm_relative':0.08,'gradient_max_abs':0.002,'gradient_relative_l2':0.08}
    plan={'status':'frozen_before_gradient_measurement','model':'Qwen/Qwen3-4B','revision':'3101254bbe4169895668a0e7653c3fd1f313576e',
          'data_sha256':sha(a.data),'source_rows_0based':selected,'groups':[rows[i]['group'] for i in selected],'prompt_lengths':lengths,
          'selection_rule':'first original decision of each of nine train groups, plus first supplemental decision; independent of measured gradients',
          'thresholds':limits,'batches':5,'learning_rate':0,'reason_for_zero_lr':'compare gradients at identical parameters throughout; not an optimizer-update or training-convergence claim',
          'numerical_candidate':'BF16 parameter/compute storage and FP32MasterAdamW unchanged; disable BF16 reduced-precision GEMM accumulation and TF32',
          'configuration_differences':'LR0, capture-only optimizer subclass, SP1 metadata reference, diagnostic duration/output paths; all actual forward/backward/loss/clipping from pinned native Verl',
          'source_sha256':{str(f):sha(f) for f in files},'formal_training':False}
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    for sp in [1,2]:
        for f in files:assert sha(f)==plan['source_sha256'][str(f)],f
        command=[sys.executable,'-m','torch.distributed.run','--standalone',f'--nproc_per_node={sp}',str(snapshot/'scripts/industrial/parity_4b_entry_20261113.py'),'--config-path',str(out),'--config-name','gradient',f'engine.ulysses_sequence_parallel_size={sp}','data.train_files='+str(out/'train.parquet'),'trainer.default_local_dir='+str(out/f'sp{sp}/checkpoints')]
        env={**os.environ,'CUDA_VISIBLE_DEVICES':'1' if sp==1 else '0,1','PYTHONPATH':str(snapshot/'src')+':'+str(snapshot/'scripts/industrial')+':'+str(ROOT/'src')+':'+str(ROOT/'scripts/industrial'),
             'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','WANDB_MODE':'disabled','UCX_VFS_ENABLE':'n','FLASH_ATTENTION_DETERMINISTIC':'1',
             'CUBLAS_WORKSPACE_CONFIG':':4096:8','PARITY_FP32_REDUCTION':'1','PARITY_CAPTURE_DIR':str(out/f'capture_sp{sp}')}
        (out/f'launch_sp{sp}.json').write_text(json.dumps({'command':command},indent=2))
        with (out/f'sp{sp}.log').open('x') as log:subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        print(json.dumps({'completed_sp':sp}),flush=True)
    def scalars(sp,key):return [float(x) for x in re.findall(r'train/'+key+r':([\deE.+-]+)',(out/f'sp{sp}.log').read_text())]
    losses=[scalars(sp,'loss') for sp in [1,2]];norms=[scalars(sp,'grad_norm') for sp in [1,2]]
    assert all(len(x)==5 for x in losses+norms)
    results=[];initial=None
    for step in range(1,6):
        one=torch.load(out/f'capture_sp1/step{step}_rank0.pt',weights_only=False);left=torch.load(out/f'capture_sp2/step{step}_rank0.pt',weights_only=False);right=torch.load(out/f'capture_sp2/step{step}_rank1.pt',weights_only=False)
        x=[];y=[];current=[]
        for a0,b,c in zip(one,left,right,strict=True):
            assert a0['shape']==b['shape']==c['shape'] and b['placement']==c['placement']==['S(0)']
            merged=torch.cat([b['initial'],c['initial']],dim=0)[:a0['shape'][0]]
            assert torch.equal(a0['initial'],merged),'comparison parameters differ'
            current.append(a0['initial'].reshape(-1))
            x.append(a0['gradient'].reshape(-1));y.append(torch.cat([b['gradient'],c['gradient']],dim=0)[:a0['shape'][0]].reshape(-1))
        current=torch.cat(current)
        if initial is None:initial=current
        assert torch.equal(initial,current),'weights changed despite LR0'
        x=torch.cat(x);y=torch.cat(y);delta=x-y
        forward=[torch.load(out/f'capture_sp{sp}/forward{step}_rank{rank}.pt',weights_only=False) for sp,rank in [(1,0),(2,0),(2,1)]]
        for key in ['input_ids','position_ids','offsets','loss_mask']:
            assert torch.equal(forward[0][key],forward[1][key]) and torch.equal(forward[0][key],forward[2][key]),key
        assert torch.equal(forward[0]['shifted_labels'],torch.cat([forward[1]['shifted_labels'],forward[2]['shifted_labels']])[:len(forward[0]['shifted_labels'])])
        r={'batch':step,'loss_abs':abs(losses[0][step-1]-losses[1][step-1]),'grad_norm_relative':abs(norms[0][step-1]-norms[1][step-1])/max(abs(norms[0][step-1]),1e-12),
           'gradient_max_abs':delta.abs().max().item(),'gradient_relative_l2':(delta.norm()/x.norm()).item(),'actual_inputs_masks_positions_labels_exact':True,
           'parameters_identical_and_frozen':True,'all_finite':bool(torch.isfinite(x).all() and torch.isfinite(y).all())}
        r['passed']=r['all_finite'] and all(r[k]<=v for k,v in limits.items());results.append(r)
    report={'status':'passed' if all(x['passed'] for x in results) else 'failed_fixed_thresholds','plan_sha256':sha(out/'plan.json'),
            'model':plan['model'],'revision':plan['revision'],'results':results,'optimizer_update_agreement_claimed':False,
            'prior_free_running_failures_remain_failures':True,'formal_training':False}
    (out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
