"""Prepare stable local paths from private assets without replacing live state.

Database data remain on local storage. Restoring their latest quiescent backup
is explicit; this is never a fresh business-database initialization shortcut.
"""
import argparse
import json
from pathlib import Path
import subprocess

PERSIST=Path('/opt/data/private/industrial-persistent')
REPO=Path('/opt/data/private/AssetOpsBench')


def alias_if_absent(path,target):
    path=Path(path);target=Path(target)
    if not target.exists():raise FileNotFoundError(target)
    if path.exists() or path.is_symlink():
        return {'path':str(path),'status':'already_persistent' if path.resolve()==target.resolve() else 'existing_preserved'}
    path.parent.mkdir(parents=True,exist_ok=True);path.symlink_to(target,target_is_directory=True)
    return {'path':str(path),'status':'persistent_alias_created'}


def prepare(roles):
    results=[]
    for role in roles:
        target=Path('/opt/data/private/miniconda3/envs')/('industrial-'+role)
        marker=target/'migration_complete.json'
        if not marker.exists() or not json.loads(marker.read_text()).get('validated'):
            raise RuntimeError('persistent environment not validated: '+role)
        results.append(alias_if_absent('/opt/industrial-envs/env-'+role,target))
    results.append(alias_if_absent('/opt/industrial-rag',PERSIST/'rag'))
    results.append(alias_if_absent('/opt/industrial-models','/opt/data/private/industrial-models'))
    results.append(alias_if_absent('/opt/industrial-documents',PERSIST/'documents'))
    toolchain=PERSIST/'toolchains/cuda-12.6.3'
    if toolchain.exists():results.append(alias_if_absent('/opt/industrial-toolchains/cuda-12.6.3',toolchain))
    upstream=PERSIST/'upstream/verl-v0.6.1'
    if upstream.exists():results.append(alias_if_absent('/opt/industrial-upstream/verl-v0.6.1',upstream))
    service=Path('/opt/industrial-services');service.mkdir(exist_ok=True)
    saved=PERSIST/'service-static'
    # Runtime binaries may be materialized locally; no active database is copied
    # or relocated onto NFS. Existing credentials and service trees are retained.
    for name in ['rootfs','downloads','service.json','industrial.ini','vm.args']:
        src=saved/name;dst=service/name
        if not src.exists():raise FileNotFoundError(src)
        if not dst.exists():subprocess.run(['cp','-a','--',str(src),str(dst)],check=True)
    (service/'data').mkdir(exist_ok=True)
    for folder in ['/opt/industrial-runtime/runs','/opt/industrial-runtime/checkpoints','/opt/industrial-training']:
        p=Path(folder);p.mkdir(parents=True,exist_ok=True)
        fs=subprocess.check_output(['findmnt','-n','-T',str(p),'-o','FSTYPE'],text=True).strip()
        if fs.startswith(('nfs','cifs','smb','fuse')):raise RuntimeError('live database/training path must remain local: '+folder)
    return results


def restore_snapshot(snapshot,python):
    snapshot=Path(snapshot).resolve();summary=json.loads((snapshot/'complete.json').read_text())
    if not summary.get('verified'):raise ValueError('snapshot is not complete/verified')
    import tarfile,hashlib,tempfile
    meta=json.loads((snapshot/'runtime/manifest.json').read_text());archive=snapshot/'runtime'/meta['archive']
    def sha(p):
        h=hashlib.sha256()
        with p.open('rb') as f:
            while b:=f.read(8*1024*1024):h.update(b)
        return h.hexdigest()
    if sha(archive)!=meta['sha256']:raise ValueError('runtime archive hash mismatch')
    with tempfile.TemporaryDirectory(prefix='industrial_restore_') as temporary:
        stage=Path(temporary)
        with tarfile.open(archive,'r:gz') as tar:
            for member in tar:
                p=Path(member.name)
                if p.is_absolute() or '..' in p.parts:raise ValueError('unsafe archive path')
            tar.extractall(stage,filter='data')
        root=stage/'checkpoint';manifest=json.loads((root/'manifest.json').read_text())
        for entry in manifest['files']:
            relative=Path(entry['path'])
            if relative.is_absolute() or '..' in relative.parts:raise ValueError('unsafe manifest file path')
            if sha(root/relative)!=entry['sha256']:raise ValueError('runtime file hash mismatch')
        # Validate BOTH stores before the first business-database write.
        couch=json.loads((snapshot/'couchdb/manifest.json').read_text())
        for row in couch['databases']:
            if row['file']!=row['name']+'.json' or Path(row['file']).name!=row['file']:raise ValueError('invalid Couch export filename')
            if sha(snapshot/'couchdb'/row['file'])!=row['sha256']:raise ValueError('Couch export checksum mismatch')
        subprocess.run([python,str(REPO/'scripts/industrial/restore_recovery.py'),'--snapshot',str(snapshot/'couchdb')],check=True)
        for run in (root/'runs').iterdir():
            destination=Path('/opt/industrial-runtime/runs')/run.name
            if destination.exists():continue
            subprocess.run(['cp','-a','--',str(run),str(destination)],check=True)
        documents=Path('/opt/industrial-documents');documents.mkdir(exist_ok=True)
        for p in (root/'documents').iterdir():
            if not (documents/p.name).exists():subprocess.run(['cp','-a','--',str(p),str(documents)],check=True)
    return {'restored_snapshot':str(snapshot),'existing_runs':'preserved','next':'Reconcile persisted operation receipts and versions before resuming; never reset old tasks.'}


def main():
    p=argparse.ArgumentParser();p.add_argument('--roles',nargs='+',choices=['app','train','verl'],default=['app','train','verl'])
    p.add_argument('--start-service',action='store_true');p.add_argument('--restore-snapshot');p.add_argument('--restore-latest',action='store_true');args=p.parse_args()
    results=prepare(args.roles);python='/opt/data/private/miniconda3/envs/industrial-app/bin/python'
    if args.start_service:
        subprocess.run([python,str(REPO/'scripts/industrial/start_couchdb.py'),'--ephemeral'],check=True)
    if args.restore_latest:
        if args.restore_snapshot:raise ValueError('choose --restore-latest or --restore-snapshot')
        args.restore_snapshot=json.loads((PERSIST/'latest_backup.json').read_text())['snapshot']
    if args.restore_snapshot:
        if not args.start_service:raise ValueError('--restore-snapshot requires --start-service')
        results.append(restore_snapshot(args.restore_snapshot,python))
    print(json.dumps({'paths':results,'live_database_storage':'local; durable private backup/restore','existing_state_preserved':True},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
