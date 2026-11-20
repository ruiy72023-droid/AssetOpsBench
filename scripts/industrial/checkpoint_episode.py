"""Per-namespace quiescent checkpoints; other independent runs may continue."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import nullcontext
import httpx

from industrial_agent.audit import save,stamp
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.native import service_config


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_episode_checkpoint(run_id,output,*,runtime_owner=None):
    env=RunEnvironment(run_id);out=Path(output)
    if (out/'manifest.json').exists():
        m=json.loads((out/'manifest.json').read_text())
        if m['run_id']!=run_id or not all(sha(out/p)==h for p,h in m['files'].items()):raise ValueError('existing checkpoint mismatch')
        return m
    out.mkdir(parents=True,exist_ok=True)
    if runtime_owner is not None:
        active_frame=getattr(getattr(runtime_owner._session,'gen',None),'gi_frame',None)
        if runtime_owner.env.run_id!=run_id or active_frame is None:
            raise ValueError('checkpoint owner must hold this live run session')
    owned_session=nullcontext() if runtime_owner is not None else env.session()
    with owned_session,tempfile.TemporaryDirectory(prefix='industrial_episode_backup_') as tmp:
        local=Path(tmp);manifest=json.loads(env.manifest_path.read_text())
        if manifest['owner']!='industrial_agent_run_v1' or manifest['run_id']!=run_id:raise ValueError('wrong namespace owner')
        with sqlite3.connect('file:'+str(env.root/'state.sqlite')+'?mode=ro',uri=True) as source:
            row=source.execute("select snapshot_json from task_snapshots where task_id='task'").fetchone();state=json.loads(row[0])
            if state['lifecycle']=='RUNNING':raise ValueError('checkpoint requires this run to be paused or terminal')
            with sqlite3.connect(local/'state.sqlite') as dest:
                source.backup(dest)
                if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite backup integrity failure')
        # The standard Agent route has two additional authoritative journals.
        # Back them up at the same quiescent boundary as business state.
        for name in ['system_graph.sqlite', 'system_agent_journal.sqlite']:
            if not (env.root/name).exists():continue
            with sqlite3.connect('file:'+str(env.root/name)+'?mode=ro',uri=True) as source:
                with sqlite3.connect(local/name) as dest:
                    source.backup(dest)
                    if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Agent SQLite backup integrity failure')
        for path in env.root.iterdir():
            if path.is_file() and (path.suffix in {'.json','.jsonl'}):shutil.copyfile(path,local/path.name)
        config=service_config();dbs=[]
        with httpx.Client(auth=(config['username'],config['password']),trust_env=False,timeout=300) as client:
            for db in manifest['databases']:
                if db not in {env.prefix+'devices',env.prefix+'workorder'}:raise ValueError('foreign export target')
                response=client.get(config['url']+'/'+db+'/_all_docs',params={'include_docs':'true'});response.raise_for_status()
                docs=[r['doc'] for r in response.json()['rows']];name=db+'.json'
                (local/name).write_text(json.dumps({'database':db,'docs':docs},ensure_ascii=False))
                dbs.append({'name':db,'file':name,'documents':len(docs),'sha256':sha(local/name)})
        files={p.name:sha(p) for p in local.iterdir() if p.is_file()}
        for name in files:
            if (out/name).exists():
                if sha(out/name)!=files[name]:raise ValueError('partial export differs; preserve it and use new output')
            else:subprocess.run(['cp','--',str(local/name),str(out/name)],check=True)
            if sha(out/name)!=files[name]:raise ValueError('terminal copy readback failed')
        result={'run_id':run_id,'at':stamp(),'lifecycle':state['lifecycle'],'files':files,'databases':dbs,
                'scope':'quiescent_single_registered_namespace','sqlite_integrity':'ok','cross_database_atomic_snapshot':False,
                'pod_loss_durability_verified':False,'restore':'restore DB exports without overwriting existing databases; restore SQLite to local block storage; reconcile changed Couch revisions/approvals'}
        save(out/'manifest.json',result);return result
