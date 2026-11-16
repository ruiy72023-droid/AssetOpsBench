"""Replay actual clipped 4B gradients against torch FP32 AdamW, not a toy model."""
import argparse,json,sys
from pathlib import Path
import torch
from local_4b_identity import sha


def main():
    p=argparse.ArgumentParser();p.add_argument('--capture-run',required=True);p.add_argument('--output',required=True);p.add_argument('--device',choices=['cpu','cuda'],default='cpu');a=p.parse_args()
    source=Path(a.capture_run).resolve();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
    plan=json.loads((source/'plan.json').read_text());assert plan['model']=='Qwen/Qwen3-4B'
    assert plan['revision']=='3101254bbe4169895668a0e7653c3fd1f313576e'
    files=[source/f'capture_sp2/step{s}_rank{r}.pt' for r in [0,1] for s in [1,2]]
    comparison={'status':'frozen_before_comparison','capture_plan_sha256':sha(source/'plan.json'),
                'files':{str(f):sha(f) for f in files},'reference':'torch.optim.AdamW foreach=False FP32 parameter/master and moments',
                'hyperparameters':{'lr':1e-4,'betas':[0.9,0.999],'eps':1e-8,'weight_decay':0.01},
                'tolerance_max_abs':1e-7,'bf16_updated_parameter_exact':True,'reference_device':a.device,
                'scope':'Same gradient inputs from actual 4B/SP2 updates. Distinct from different-world free-running trajectory agreement.',
                'driver_sha256':sha(__file__)}
    (out/'plan.json').write_text(json.dumps(comparison,indent=2)+'\n')
    torch.set_num_threads(4);results=[]
    for rank in [0,1]:
        first=torch.load(source/f'capture_sp2/step1_rank{rank}.pt',map_location='cpu',weights_only=False)
        params=[torch.nn.Parameter(x['initial'].float().to(a.device).clone()) for x in first]
        optimizer=torch.optim.AdamW(params,lr=1e-4,betas=(0.9,0.999),eps=1e-8,weight_decay=0.01,foreach=False)
        for step in [1,2]:
            captured=torch.load(source/f'capture_sp2/step{step}_rank{rank}.pt',map_location='cpu',weights_only=False)
            for param,item in zip(params,captured,strict=True):param.grad=item['gradient'].float().to(a.device).clone()
            optimizer.step();maximum={k:0.0 for k in ['master','exp_avg','exp_avg_sq']};exact=True;finite=True
            for param,item in zip(params,captured,strict=True):
                reference={'master':param.detach(),**{k:optimizer.state[param][k] for k in ['exp_avg','exp_avg_sq']}}
                for key,value in reference.items():
                    actual=item[key].to(a.device)
                    finite &= bool(torch.isfinite(value).all() and torch.isfinite(actual).all())
                    maximum[key]=max(maximum[key],(value-actual).abs().max().item())
                exact &= torch.equal(param.detach().bfloat16().float(),item['updated'].to(a.device))
                assert int(optimizer.state[param]['step'])==step
            results.append({'rank':rank,'step':step,'parameters':len(params),'max_abs_differences':maximum,
                            'bf16_updated_parameter_exact':exact,'all_finite':finite,
                            'passed':exact and finite and all(v<=comparison['tolerance_max_abs'] for v in maximum.values())})
    report={'status':'passed' if all(x['passed'] for x in results) else 'failed','model':plan['model'],'revision':plan['revision'],
            'plan_sha256':sha(out/'plan.json'),'actual_4b_clipped_gradients':True,'results':results,'formal_training':False}
    (out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
