"""Isolated upstream installation/audit; no custom optimizer or rollout update.

Consumes a completed pip resolver report, retains all commands and failures,
and never upgrades the existing app/train/reference environments.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import traceback
import httpx

ROOT=Path(__file__).resolve().parents[2]
PYTHON='/opt/industrial-envs/env-verl/bin/python'
SOURCE=Path('/opt/industrial-upstream/verl-v0.6.1')
COMMIT='d62da4950573d7a4b7ef2362337952e7ab59e78d'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--resolver-pid',type=int,required=True);args=parser.parse_args()
    out=Path(args.output).resolve();out.mkdir(exist_ok=True)
    requirements=out/'requirements.txt'
    if not requirements.exists():requirements.write_bytes((ROOT/'configs/industrial/verl_h1_candidate_requirements.txt').read_bytes())
    def event(kind,**fields):
        row={'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'kind':kind,**fields}
        with (out/'environment_events.jsonl').open('a') as stream:
            stream.write(json.dumps(row,ensure_ascii=False)+'\n');stream.flush();os.fsync(stream.fileno())
        print(json.dumps(row,ensure_ascii=False),flush=True)
    def run(name,command):
        event('command_started',name=name,command=command)
        with (out/(name+'.log')).open('a') as log:
            result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false'})
        event('command_finished',name=name,returncode=result.returncode)
        if result.returncode:raise RuntimeError(name+' failed; see '+str(out/(name+'.log')))
    try:
        commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=SOURCE,text=True).strip()
        if commit!=COMMIT or subprocess.check_output(['git','status','--porcelain'],cwd=SOURCE,text=True).strip():raise ValueError('upstream commit mismatch or modified checkout')
        report=out/'dependency_resolution.json';event('waiting_for_resolver',pid=args.resolver_pid,commit=commit)
        while True:
            proc=Path('/proc')/str(args.resolver_pid)
            finished=not proc.exists() or (proc/'stat').read_text().split()[2]=='Z'
            if finished:
                if not report.exists():raise RuntimeError('resolver exited without a successful report; inspect dependency_resolution.log')
                break
            time.sleep(2)
        resolved=json.loads(report.read_text())
        versions={p['metadata']['name'].lower().replace('_','-'):p['metadata']['version'] for p in resolved['install']}
        if versions.get('torch')!='2.7.0' or versions.get('vllm')!='0.9.2':raise ValueError('resolved torch/vllm changed from selected candidate')
        event('dependencies_resolved',package_count=len(versions),report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
        locked=out/'resolved_requirements.txt'
        locked.write_text('\n'.join(name+'=='+version for name,version in sorted(versions.items()) if name!='verl')+'\n')
        event('install_requirements_frozen',sha256=hashlib.sha256(requirements.read_bytes()).hexdigest())
        run('install',[PYTHON,'-m','pip','install','--report',str(out/'installed_packages_report.json'),'-r',str(locked),str(SOURCE)])
        wheel_name='flash_attn-2.8.3+cu12torch2.7cxx11abiTRUE-cp310-cp310-linux_x86_64.whl'
        wheel=Path('/opt/industrial-wheels')/wheel_name;wheel.parent.mkdir(exist_ok=True)
        url='https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/'+wheel_name
        event('official_flash_attention_wheel_download',url=url)
        if not wheel.exists():
            from download_primary_wheel import download
            download(url,wheel)
        wheel_sha=hashlib.sha256(wheel.read_bytes()).hexdigest()
        (out/'flash_attention_wheel.json').write_text(json.dumps({'official_url':url,'path':str(wheel),'sha256':wheel_sha,'bytes':wheel.stat().st_size},indent=2))
        run('flash_attention_install',[PYTHON,'-m','pip','install','--report',str(out/'flash_attention_install_report.json'),str(wheel)])
        run('pip_check',[PYTHON,'-m','pip','check'])
        with (out/'environment.lock.txt').open('w') as stream:subprocess.run([PYTHON,'-m','pip','freeze'],stdout=stream,check=True)
        audit='''import json,importlib,importlib.metadata,traceback,torch
result={'versions':{},'imports':{},'training_acceptance':False}
for name in ['verl','torch','transformers','peft','vllm','ray','tensordict','torchdata','flash-attn']:
 result['versions'][name]=importlib.metadata.version(name)
for name in ['verl.trainer.sft_trainer','verl.workers.engine.fsdp.transformer_impl','verl.workers.roles.utils.losses','verl.experimental.agent_loop.agent_loop','verl.workers.rollout.vllm_rollout.vllm_async_server']:
 try:importlib.import_module(name);result['imports'][name]={'ok':True}
 except Exception as error:result['imports'][name]={'ok':False,'kind':type(error).__name__,'reason':str(error),'traceback':traceback.format_exc()}
result['gpu']={'available':torch.cuda.is_available(),'count':torch.cuda.device_count(),'cuda':torch.version.cuda}
if torch.cuda.is_available():
 x=torch.randn(128,128,device='cuda',dtype=torch.bfloat16,requires_grad=True);(x@x).float().square().mean().backward();torch.cuda.synchronize()
 result['gpu'].update(name=torch.cuda.get_device_name(),bf16_backward_finite=bool(torch.isfinite(x.grad).all()))
 from flash_attn import flash_attn_func
 q=torch.randn(1,16,2,64,device='cuda',dtype=torch.bfloat16,requires_grad=True);k=q.detach().clone().requires_grad_();v=q.detach().clone().requires_grad_()
 flash_attn_func(q,k,v,causal=True).float().square().mean().backward();torch.cuda.synchronize()
 result['gpu']['flash_attention_backward_finite']=bool(torch.isfinite(q.grad).all())
print(json.dumps(result,indent=2))
'''
        result=subprocess.run([PYTHON,'-c',audit],cwd=SOURCE,text=True,capture_output=True,env={**os.environ,'OMP_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false'})
        (out/'runtime_audit.stdout.log').write_text(result.stdout);(out/'runtime_audit.stderr.log').write_text(result.stderr)
        if result.returncode:raise RuntimeError('runtime audit failed; see runtime_audit logs')
        # Upstream modules may print diagnostic lines before the JSON report.
        start=result.stdout.find('{\n  "versions"');data=json.loads(result.stdout[start:])
        (out/'runtime_audit.json').write_text(json.dumps(data,indent=2))
        passed=all(v['ok'] for v in data['imports'].values()) and data['gpu'].get('bf16_backward_finite',False) and data['gpu'].get('flash_attention_backward_finite',False)
        event('runtime_audit_finished',passed=passed,formal_sft_or_grpo_completed=False)
        if not passed:raise RuntimeError('one or more official runtime imports or CUDA checks failed; retained exact traceback')
    except Exception as error:
        event('environment_gate_failed',error_kind=type(error).__name__,reason=str(error));raise


if __name__=='__main__':main()
