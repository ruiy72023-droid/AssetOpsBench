"""Quiescent runtime/RAG archive with SQLite backups and NFS readback hashes.

This is a recovery artifact, not evidence of persistent-volume durability.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import uuid


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        while block:=stream.read(8*1024*1024):h.update(block)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--quiescent',action='store_true');args=parser.parse_args()
    if not args.quiescent:raise ValueError('stop project writers and explicitly request --quiescent')
    processes=subprocess.check_output(['ps','-eo','args'],text=True).splitlines()
    writers=[p for p in processes if (p.startswith('/opt/industrial-envs/env-app/bin/python scripts/industrial/run_api_demos.py') or p.startswith('/opt/industrial-envs/env-app/bin/python -m industrial_agent run ') or p.startswith('/opt/industrial-envs/env-app/bin/python -m industrial_agent resume '))]
    if writers:raise RuntimeError('active project writers still present; checkpoint refused')
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    stage=Path('/opt/industrial-runtime/checkpoints')/uuid.uuid4().hex;stage.mkdir(parents=True)
    runs=Path('/opt/industrial-runtime/runs');run_ids=[]
    for registration in sorted(runs.glob('*/registration.json')):
        meta=json.loads(registration.read_text())
        if meta['owner']!='industrial_agent_run_v1':continue
        root=registration.parent;run_ids.append(meta['run_id']);target=stage/'runs'/root.name
        shutil.copytree(root,target,ignore=shutil.ignore_patterns('state.sqlite','state.sqlite-journal','state.sqlite-wal','state.sqlite-shm'))
        if (root/'state.sqlite').exists():
            with sqlite3.connect('file:'+str(root/'state.sqlite')+'?mode=ro',uri=True) as source,sqlite3.connect(target/'state.sqlite') as backup:
                source.backup(backup)
                if backup.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite backup failed integrity check')
    shutil.copytree('/opt/industrial-rag',stage/'rag',ignore=shutil.ignore_patterns('*.tmp'))
    document=Path('/opt/industrial-documents/Daikin_D-EOMZC00106-17_08EN.pdf')
    (stage/'documents').mkdir();shutil.copy2(document,stage/'documents'/document.name)
    files=[{'path':str(p.relative_to(stage)),'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(stage.rglob('*')) if p.is_file()]
    manifest={'scope':'quiescent_registered_runtime_and_RAG','runs':run_ids,'files':files,
        'sqlite_backup_api':True,'couchdb_export':'separate save_recovery.py artifact required',
        'models':'persistent /opt/data/private/industrial-models; see checked download manifests',
        'pod_loss_durability_verified':False}
    (stage/'manifest.json').write_text(json.dumps(manifest,indent=2))
    archive=stage.parent/(stage.name+'.tar.gz')
    with tarfile.open(archive,'w:gz') as tar:tar.add(stage,arcname='checkpoint')
    destination=output/'runtime_rag.tar.gz';shutil.copyfile(archive,destination)
    if sha(destination)!=sha(archive):raise ValueError('NFS archive readback hash mismatch')
    summary={'archive':destination.name,'sha256':sha(destination),'bytes':destination.stat().st_size,'registered_runs':len(run_ids),'files':len(files),'pod_loss_durability_verified':False}
    with (output/'manifest.json').open('x') as stream:json.dump(summary,stream,indent=2)
    shutil.copyfile(stage/'manifest.json',output/'files_manifest.json')
    print(json.dumps(summary))


if __name__=='__main__':main()
