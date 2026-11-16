"""Save a fresh quiescent durable recovery bundle after collection writers exit."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import json,os,subprocess,time,hashlib
ROOT=Path('/opt/data/private/AssetOpsBench');BASE=Path('/opt/data/private/industrial-persistent');APP='/opt/data/private/miniconda3/envs/industrial-app/bin/python'
LOG=BASE/'backup_events.jsonl'
WRITER_SCRIPTS={'run_benchmark.py','run_api_demos.py','sample_grpo_group.py','verl_environment_worker.py','run_recovery_study.py','run_replanning_study.py','train_sft.py','update_grpo_group.py','run_verl_sft.py','continue_v4_pretraining.py'}

def writers():
    found=[]
    for p in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv=[x.decode(errors='replace') for x in p.read_bytes().split(b'\0') if x]
            if any(Path(x).name in WRITER_SCRIPTS for x in argv[1:]) or ('industrial_agent' in argv and any(x in argv for x in ['run','resume'])):found.append(int(p.parent.name))
        except OSError:pass
    return found

def event(kind,**fields):
    row={'at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'kind':kind,**fields}
    with LOG.open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
    print(json.dumps(row,ensure_ascii=False),flush=True)

def main():
    event('waiting_for_quiescent_project',writers=writers());start=time.monotonic()
    while writers():
        if time.monotonic()-start>86400:raise RuntimeError('24h quiet-wait limit reached; current jobs preserved')
        time.sleep(30)
    # No process is stopped or killed. Recheck before publishing the backup.
    if not (Path(APP).parents[1]/'migration_complete.json').exists():raise RuntimeError('persistent app environment not validated')
    snapshot=BASE/'backups'/datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d_%H%M%S');snapshot.mkdir(parents=True,exist_ok=False)
    for stage,script,target in [('couchdb','save_recovery.py','couchdb'),('runtime','save_runtime_checkpoint.py','runtime')]:
        if writers():raise RuntimeError('new writer appeared; incomplete backup not published')
        command=[APP,str(ROOT/'scripts/industrial'/script),'--quiescent','--output',str(snapshot/target)]
        event('backup_stage_started',stage=stage,snapshot=str(snapshot),command=command)
        with (snapshot/(stage+'.log')).open('ab') as log:result=subprocess.run(command,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src')},stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(stage+' snapshot failed; retain incomplete export')
    if writers():raise RuntimeError('writer observed during export; backup not published')
    command=[APP,str(ROOT/'scripts/industrial/verify_runtime_checkpoint.py'),'--snapshot',str(snapshot/'runtime')]
    with (snapshot/'verify.log').open('ab') as log:subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    # CouchDB export hashes are verified by reading every saved file now.
    manifest=json.loads((snapshot/'couchdb/manifest.json').read_text())
    for row in manifest['databases']:
        if hashlib.sha256((snapshot/'couchdb'/row['file']).read_bytes()).hexdigest()!=row['sha256']:raise ValueError('Couch export readback mismatch')
    complete={'verified':True,'at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'snapshot':str(snapshot),'quiescent_application_export':True,'cross_database_atomic_snapshot':False,'automatic_pod_loss_recovery_tested':False}
    q=Path('/tmp/industrial_backup_complete.json');q.write_text(json.dumps(complete,indent=2));subprocess.run(['cp','--',str(q),str(snapshot/'complete.json')],check=True)
    subprocess.run(['cp','--',str(q),str(BASE/'latest_backup.json')],check=True)
    assert json.loads((BASE/'latest_backup.json').read_text())==complete
    event('persistent_backup_verified',**complete)
    # Complete the environment handover only after all legacy interpreter
    # processes (including the readonly monitor) have exited naturally.
    while True:
        legacy=[]
        for cmdline in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                argv=cmdline.read_bytes().split(b'\0')
                if argv and argv[0].startswith(b'/opt/industrial-envs/'):
                    legacy.append(int(cmdline.parent.name))
            except OSError:pass
        if not legacy:break
        if time.monotonic()-start>86400:raise RuntimeError('backup saved; environment handover waiting for legacy processes')
        event('handover_waiting_for_legacy_processes',pids=legacy);time.sleep(30)
    for role in ['app','train','verl']:
        target=Path('/opt/data/private/miniconda3/envs')/('industrial-'+role)
        if not json.loads((target/'migration_complete.json').read_text()).get('validated'):raise RuntimeError('environment not validated: '+role)
    for role in ['app','train','verl']:
        old=Path('/opt/industrial-envs')/('env-'+role);target=Path('/opt/data/private/miniconda3/envs')/('industrial-'+role)
        if old.is_symlink() and old.resolve()==target:continue
        if old.exists():
            backup=old.with_name(old.name+'.before-persistent-20261105')
            if backup.exists():raise RuntimeError('legacy backup already exists; do not overwrite')
            subprocess.run(['mv','--',str(old),str(backup)],check=True)
        old.symlink_to(target,target_is_directory=True)
    rag=Path('/opt/industrial-rag');target=BASE/'rag'
    if not rag.is_symlink():
        if rag.exists():subprocess.run(['mv','--',str(rag),'/opt/industrial-rag.before-persistent-20261105'],check=True)
        rag.symlink_to(target,target_is_directory=True)
    event('persistent_environment_handover_complete',original_environments='retained as before-persistent backups',live_database_paths='unchanged local storage')

if __name__=='__main__':
    try:main()
    except BaseException as e:event('backup_not_published',error_kind=type(e).__name__,reason=str(e));raise
