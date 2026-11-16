"""Run official verl SFT and resume diagnostics after isolated import audit.

This controller launches upstream commands; it contains no training loop/loss.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[2]
PYTHON='/opt/industrial-envs/env-verl/bin/python'


def main():
    p=argparse.ArgumentParser();p.add_argument('--environment',required=True);p.add_argument('--installer-pid',required=True,type=int);p.add_argument('--output',required=True);p.add_argument('--local-output',default='/opt/industrial-training/verl_sft_diagnostic_20261104');args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
    env=Path(args.environment).resolve();local=Path(args.local_output).resolve()
    def event(kind,**fields):
        entry={'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'kind':kind,**fields}
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(entry,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        print(json.dumps(entry,ensure_ascii=False),flush=True)
    def backup(source,name):
        destination=out/name
        subprocess.run(['cp','-a','--',str(source),str(destination)],check=True)
        def sha(path):
            h=hashlib.sha256()
            with path.open('rb') as f:
                while data:=f.read(8*1024*1024):h.update(data)
            return h.hexdigest()
        hashes={str(path.relative_to(source)):sha(path) for path in source.rglob('*') if path.is_file()}
        if not all(sha(destination/key)==value for key,value in hashes.items()):raise ValueError('framework checkpoint readback mismatch')
        (out/(name+'.sha256.json')).write_text(json.dumps(hashes,indent=2));event('checkpoint_copied_verified',path=str(destination),files=len(hashes))
    try:
        event('waiting_for_isolated_environment',path=str(env),installer_pid=args.installer_pid)
        audit=env/'runtime_audit.json'
        while not audit.exists():
            proc=Path('/proc')/str(args.installer_pid)
            if not proc.exists() or (proc/'stat').read_text().split()[2]=='Z':raise RuntimeError('environment audit did not pass; inspect installer logs before training')
            time.sleep(2)
        data=json.loads(audit.read_text())
        needed=['verl.trainer.sft_trainer','verl.workers.engine.fsdp.transformer_impl','verl.workers.roles.utils.losses']
        if not all(data['imports'][name]['ok'] for name in needed) or not data['gpu'].get('bf16_backward_finite'):raise RuntimeError('official SFT imports/CUDA audit not passed; GRPO audit is independent')
        free=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits'],text=True).strip())
        if free<10000:raise RuntimeError('need 10000MiB free for isolated 1K diagnostic; retain other processes and schedule after their GPU work')
        command=[PYTHON,'-u','scripts/industrial/run_verl_sft.py','--diagnostic','--context','1024','--steps','2','--output',str(local)]
        for name,cmd in [('official_sft_2_steps',command),('official_sft_resume_to_4',command[:command.index('--steps')+1]+['4']+command[command.index('--steps')+2:]+['--resume',str(local/'checkpoints/global_step_2')])]:
            event('stage_started',stage=name,command=cmd,diagnostic_only=True)
            with (out/(name+'.log')).open('a') as f:result=subprocess.run(cmd,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
            event('stage_finished',stage=name,returncode=result.returncode)
            if result.returncode:raise RuntimeError(name+' failed; see saved log')
            step='2' if name=='official_sft_2_steps' else '4';checkpoint=local/'checkpoints'/('global_step_'+step)
            if not checkpoint.exists():raise RuntimeError('official trainer did not produce expected checkpoint '+step)
            backup(checkpoint,'global_step_'+step)
        event('official_sft_diagnostic_and_resume_commands_completed',formal_industrial_sft=False,grpo_completed=False,requires_weight_and_restore_audit=True)
    except Exception as error:
        event('framework_diagnostic_gate_failed',error_kind=type(error).__name__,reason=str(error));raise


if __name__=='__main__':main()
