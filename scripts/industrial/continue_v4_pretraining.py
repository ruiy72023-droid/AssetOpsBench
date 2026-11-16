"""Execute serial empirical gates on frozen source; never auto-accept semantics.

This controller runs capacity/resume and a real untrained development baseline.
It deliberately cannot mark P12/P13/P15 complete or start formal training while
the separately recorded empirical and semantic acceptance report is missing.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.audit import ROOT, stamp

APP='/opt/industrial-envs/env-app/bin/python'
TRAIN='/opt/industrial-envs/env-train/bin/python'
VERL='/opt/industrial-envs/env-verl/bin/python'


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        while chunk:=f.read(8*1024*1024):h.update(chunk)
    return h.hexdigest()


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--custom-pid',type=int,required=True)
    p.add_argument('--custom-output',required=True);p.add_argument('--resume',action='store_true')
    p.add_argument('--after-controller-pid',type=int);p.add_argument('--reuse-baseline')
    p.add_argument('--native-config-name',default='verl_sft_h1_long_candidate_v3');a=p.parse_args()
    out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=a.resume)
    local=Path('/opt/industrial-training')/out.name
    legacy_local=Path('/opt/industrial-training/v4_pretraining_controller')
    if out.name=='pretraining_controller' and (legacy_local/'source').exists():local=legacy_local
    local.mkdir(exist_ok=True)
    lock=(local/'writer.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    def event(kind,**fields):
        row={'at':stamp(),'kind':kind,**fields}
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        (out/'status.json').write_text(json.dumps(row,ensure_ascii=False,indent=2))
        print(json.dumps(row,ensure_ascii=False),flush=True)
    if a.after_controller_pid:
        previous=Path('/proc')/str(a.after_controller_pid)
        while previous.exists() and (previous/'stat').read_text().split()[2]!='Z':
            if b'continue_v4_pretraining.py' not in (previous/'cmdline').read_bytes():raise ValueError('previous controller PID identity changed')
            event('waiting_for_previous_controller',pid=a.after_controller_pid);time.sleep(30)
    # Freeze a restorable source bundle before any following stage starts.
    archive=out/'source_bundle.tar.gz';source=local/'source'
    if not archive.exists():
        files={}
        with tarfile.open(archive,'w:gz') as tar:
            for root in ('src/industrial_agent','scripts/industrial','configs/industrial','data/industrial','tests/industrial'):
                for path in sorted((ROOT/root).rglob('*')):
                    if path.is_file() and '__pycache__' not in path.parts and path.suffix!='.pyc':
                        name=str(path.relative_to(ROOT));files[name]=sha(path);tar.add(path,arcname=name)
        (out/'source_files.json').write_text(json.dumps(files,indent=2))
    files=json.loads((out/'source_files.json').read_text())
    if not source.exists():
        source.mkdir()
        with tarfile.open(archive,'r:gz') as tar:tar.extractall(source,filter='data')
    if any(sha(source/name)!=expected for name,expected in files.items()):raise ValueError('frozen source mismatch; preserve it and create a new controller generation')
    env={**os.environ,'PYTHONPATH':str(source/'src'),'PYTHONDONTWRITEBYTECODE':'1','TOKENIZERS_PARALLELISM':'false','OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4'}
    profile='configs/industrial/context_v4_49k_candidate.json'
    shared=ROOT/'artifacts/industrial/shared_teacher_v4_20261105/sft_data/train.jsonl'
    def run(name,command):
        receipt=out/(name+'.json')
        if receipt.exists():return json.loads(receipt.read_text())['returncode']
        event('stage_started',stage=name,command=command,frozen_source_sha256=sha(archive))
        with (out/(name+'.log')).open('a') as log:
            child=subprocess.Popen(command,cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            last=0
            while child.poll() is None:
                if time.monotonic()-last>=60:
                    event('stage_running',stage=name,pid=child.pid);last=time.monotonic()
                time.sleep(3)
            code=child.wait()
        receipt.write_text(json.dumps({'command':command,'returncode':code,'finished_at':stamp()},indent=2))
        event('stage_finished',stage=name,returncode=code,acceptance='execution only; inspect raw evidence')
        return code
    def backup_tree(path,name):
        destination=out/name;receipt=out/(name+'.sha256.json')
        if receipt.exists():return
        if not destination.exists():subprocess.run(['cp','-a','--',str(path),str(destination)],check=True)
        hashes={str(p.relative_to(path)):sha(p) for p in path.rglob('*') if p.is_file()}
        if any(sha(destination/n)!=h for n,h in hashes.items()):raise ValueError('checkpoint copy readback mismatch')
        receipt.write_text(json.dumps(hashes,indent=2));event('checkpoint_archived_verified',path=str(destination),files=len(hashes))
    custom=Path(a.custom_output)
    proc=Path('/proc')/str(a.custom_pid)
    while proc.exists() and (proc/'stat').read_text().split()[2]!='Z':
        cmd=(proc/'cmdline').read_bytes()
        if b'gpu_smoke.py' not in cmd or str(custom).encode() not in cmd:raise ValueError('custom PID identity changed')
        event('waiting_for_owned_custom_capacity',pid=a.custom_pid);time.sleep(30)
    summary=custom/'summary.json'
    event('custom_capacity_finished',summary_present=summary.exists(),formal_sft=False)
    if summary.exists():backup_tree(custom,'custom_capacity_checkpoint')
    # Continue this independent route even if the custom capacity failed.
    free=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits'],text=True).strip())
    if free<22000:raise RuntimeError('GPU occupied by another job; leave it intact and resume controller after scheduling')
    custom_trainer=local/'custom_trainer_diagnostic'
    trainer_command=[TRAIN,str(source/'scripts/industrial/train_sft.py'),'--diagnostic','--diagnostic-steps','20',
                     '--data',str(shared),'--card',str(shared.parent/'data_card.json'),'--output',str(custom_trainer),
                     '--context','49152','--context-profile',profile,'--accumulation','2']
    if run('custom_actual_trainer_20',trainer_command)==0:
        resumed=trainer_command.copy();resumed[resumed.index('--diagnostic-steps')+1]='21'
        resumed+=['--resume',str(custom_trainer/'checkpoint_000020')]
        if run('custom_actual_trainer_resume_21',resumed)==0:
            backup_tree(custom_trainer/'checkpoint_000021','custom_actual_trainer_checkpoint_21')
    native=local/'verl_capacity_49k'
    command=[VERL,str(source/'scripts/industrial/run_verl_sft.py'),'--diagnostic','--capacity-probe','--capacity-row','917','--data',str(shared),
             '--context','49152','--context-profile',profile,'--config-name',a.native_config_name,'--steps','20','--output',str(native)]
    if run('verl_capacity_20',command)==0:
        checkpoint=native/'checkpoints/global_step_20'
        if not checkpoint.exists():raise ValueError('native successful command has no step20 checkpoint')
        resumed=command.copy();resumed[resumed.index('--steps')+1]='21';resumed+=['--resume',str(checkpoint)]
        if run('verl_capacity_resume_21',resumed)==0:
            backup_tree(native/'checkpoints/global_step_21','verl_capacity_global_step_21')
            backup_tree(native/'checkpoints/global_step_20'/'huggingface','verl_capacity_step20_model_metadata')
    if a.reuse_baseline:
        previous=Path(a.reuse_baseline)
        summary=json.loads((previous/'summary.json').read_text());protocol=json.loads((previous/'protocol.json').read_text())
        health=json.loads((previous.parent/'baseline_health.json').read_text())
        expected=json.loads((source/profile).read_text())
        if summary['n']!=42 or summary['scope']!='full_split' or protocol['split']!='dev' or health['context_profile']!=expected:
            raise ValueError('previous complete baseline/context evidence mismatch; do not fabricate or repeat it')
        manifest=json.loads((source/'data/industrial/benchmark_v4/manifest.json').read_text())
        from industrial_agent.state.store import digest
        if protocol['dataset_manifest']['hashes']!=manifest['hashes'] or protocol['budget_sha256']!=digest((source/'configs/industrial/generous.example.yaml').read_text()):
            raise ValueError('baseline dataset/budget differs from current common protocol')
        changed=[name for name,h in protocol['source_hashes'].items() if not name.startswith('src/industrial_agent/training/') and files.get(name)!=h]
        if changed:raise ValueError('baseline runtime source changed: '+str(changed))
        event('baseline_reused_without_rerun',source=str(previous),summary_sha256=sha(previous/'summary.json'),
              training_module_changes_not_used_by_inference=True,formal_training_started=False)
        return
    # Freeze the NEW evaluation scorer without modifying the original v4 release.
    release=source/'data/industrial/benchmark_v4/evaluation_v4r2.json'
    if not release.exists():
        release.write_text(json.dumps({'status':'frozen_for_evaluation','code_files':{k:v for k,v in files.items() if k.startswith('src/industrial_agent/')},
                                       'predecessor':'release_v4.json','scorer_sha256':files['src/industrial_agent/benchmark.py'],
                                       'source_archive':str(archive),'source_archive_sha256':sha(archive),'original_verdicts_preserved':True},indent=2))
        (out/'evaluation_release.json').write_bytes(release.read_bytes())
    import httpx
    try:
        with httpx.Client(trust_env=False,timeout=2) as c:c.get('http://127.0.0.1:18085/health').raise_for_status()
    except httpx.RequestError:pass
    else:raise ValueError('baseline port already occupied; leave existing server intact')
    server_command=[TRAIN,str(source/'scripts/industrial/serve_local_coordinator.py'),'--port','18085','--context','49152','--context-profile',profile,'--audit',str(out/'base_server.jsonl')]
    with (out/'base_server.log').open('a') as log:
        server=subprocess.Popen(server_command,cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        event('owned_base_server_started',pid=server.pid,command=server_command)
        try:
            while True:
                if server.poll() is not None:raise ValueError('owned baseline server failed; inspect its log')
                try:
                    with httpx.Client(trust_env=False,timeout=2) as c:
                        health=c.get('http://127.0.0.1:18085/health').json()
                        if health.get('ready'):break
                except httpx.RequestError:pass
                time.sleep(3)
            (out/'baseline_health.json').write_text(json.dumps(health,indent=2))
            baseline=out/'base_dev_full'
            command=[APP,str(source/'scripts/industrial/run_benchmark.py'),'--dataset','data/industrial/benchmark_v4','--release','evaluation_v4r2.json','--split','dev','--workers','1','--local-model','Qwen3-1.7B:base','--local-url','http://127.0.0.1:18085/v1','--output',str(baseline)]
            if baseline.exists():command+=['--resume']
            run('base_dev_full',command)
        finally:
            server.terminate();server.wait();event('owned_base_server_stopped',pid=server.pid)
    event('pretraining_commands_finished',formal_training_started=False,
          remaining=['semantic source adjudication','capacity/restore inspection','shared acceptance','formal SFT/GRPO/dev/test/P14/P15'])


if __name__=='__main__':main()
