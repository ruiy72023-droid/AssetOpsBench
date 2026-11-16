"""Read-only new-terminal inventory; no API generation, restore or reset."""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path('/opt/data/private/AssetOpsBench')
PERSIST=Path('/opt/data/private/industrial-persistent')


def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        while block:=stream.read(8*1024*1024):digest.update(block)
    return digest.hexdigest()


def main():
    p=argparse.ArgumentParser();p.add_argument('--output');args=p.parse_args()
    result={'at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'mode':'read_only_no_paid_requests_no_restore',
            'private_mounted':ROOT.exists(),'environments':{},'datasets':{},'service':{},'paid_api_control':{},'local_project_processes':[]}
    for role in ('app','train','verl'):
        prefix=Path('/opt/data/private/miniconda3/envs/industrial-'+role);marker=prefix/'migration_complete.json'
        result['environments'][role]={'path':str(prefix),'python_exists':(prefix/'bin/python').exists(),
                                      'migration_validated':json.loads(marker.read_text()).get('validated') if marker.exists() else False}
    for name,relative in {'original':'shared_teacher_v4_20261105/sft_data/train.jsonl',
                          'candidate':'shared_teacher_v4_filtered_candidate_v1_20261105/sft_data/train.jsonl'}.items():
        file=ROOT/'artifacts/industrial'/relative
        result['datasets'][name]={'exists':file.exists(),'sha256':sha(file) if file.exists() else None}
    control=PERSIST/'api_spending_control.json'
    if control.exists():
        cfg=json.loads(control.read_text());result['paid_api_control']={k:cfg.get(k) for k in ('paid_api_enabled','batch_id','batch_token_limit','max_calls','total_output_limit_validated_models')}
    backup=PERSIST/'latest_backup.json'
    result['latest_backup']=json.loads(backup.read_text()) if backup.exists() else None
    if result['latest_backup']:
        snapshot=Path(result['latest_backup']['snapshot']);result['backup_complete_exists']=(snapshot/'complete.json').exists()
    service=Path('/opt/industrial-services/service.json')
    if service.exists():
        import httpx
        cfg=json.loads(service.read_text())
        try:
            with httpx.Client(auth=(cfg['username'],cfg['password']),trust_env=False,timeout=15) as client:
                r=client.get(cfg['url']+'/');r.raise_for_status();result['service']['version']=r.json().get('version')
                r=client.get(cfg['url']+'/_all_dbs');r.raise_for_status();result['service'].update(reachable=True,project_databases=sum(n.startswith('industrial_') for n in r.json()))
        except Exception as exc:result['service'].update(reachable=False,error_kind=type(exc).__name__)
    else:result['service']={'reachable':False,'configuration_exists':False}
    result['registered_local_runs']=len(list(Path('/opt/industrial-runtime/runs').glob('*/registration.json')))
    for name,cmd in {'gpu':['nvidia-smi','--query-gpu=name,memory.total,memory.used,driver_version','--format=csv,noheader'],
                     'private_filesystem':['findmnt','-n','-T','/opt/data/private','-o','FSTYPE'],
                     'runtime_filesystem':['findmnt','-n','-T','/opt','-o','FSTYPE']}.items():
        try:result[name]=subprocess.check_output(cmd,text=True,stderr=subprocess.DEVNULL).strip()
        except (OSError,subprocess.CalledProcessError) as exc:result[name]={'unavailable':type(exc).__name__}
    targets={'train_sft.py','run_verl_sft.py','sft_trainer','run_benchmark.py','audit_teacher_semantics.py','retry_semantic_truncations.py','continue_v4_pretraining.py','deferred_persistent_backup.py'}
    for proc in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv=[x.decode(errors='replace') for x in proc.read_bytes().split(b'\0') if x]
            matched=sorted({Path(x).name for x in argv}&targets)
            if matched:result['local_project_processes'].append({'pid':int(proc.parent.name),'programs':matched})
        except OSError:pass
    result['note']='Inventory only; missing paths/health do not authorize reset or prove semantic/training acceptance. Never reuse old PIDs.'
    text=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:
        path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text+'\n')
    print(text)


if __name__=='__main__':main()
