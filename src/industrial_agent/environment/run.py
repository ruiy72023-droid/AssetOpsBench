"""Registered sandbox generations, guarded reset, and deterministic private state."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import random
import re
import shutil
import tempfile

import httpx

from industrial_agent.native import namespace,service_config
from industrial_agent.state.store import Store,digest,canonical
from .simulator import CouchSimulator


ROOT=Path(os.getenv('INDUSTRIAL_RUN_ROOT', '/opt/industrial-runtime/runs'))


class RunEnvironment:
    def __init__(self,run_id):
        if not re.fullmatch(r'env_[a-z0-9][a-z0-9_]{0,50}',run_id):
            raise ValueError('only explicitly registered env_* sandbox run IDs are allowed')
        self.run_id=run_id;self.root=ROOT/run_id
        self.prefix=namespace(run_id)
        self.manifest_path=self.root/'registration.json'

    @contextmanager
    def session(self):
        locks=Path(tempfile.gettempdir())/'industrial_gateway_locks';locks.mkdir(exist_ok=True)
        with (locks/(self.prefix.rstrip('_')+'.session.lock')).open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)

    @contextmanager
    def ownership(self):
        locks=Path(tempfile.gettempdir())/'industrial_gateway_locks';locks.mkdir(exist_ok=True)
        with (locks/(self.prefix.rstrip('_')+'.lock')).open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)

    def _write(self,path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(path.suffix+'.tmp')
        with tmp.open('w') as f:f.write(canonical(value));f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)

    def initialize(self,scenario):
        if self.manifest_path.exists():
            manifest=json.loads(self.manifest_path.read_text())
            if manifest['scenario_hash']!=digest(scenario):raise ValueError('run scenario changed; explicit new run required')
            if manifest['status']!='ready':raise RuntimeError('interrupted reset requires resuming the same reset_id')
            return self.open()
        c=service_config()
        with self.ownership(),httpx.Client(auth=(c['username'],c['password']),trust_env=False,timeout=300) as client:
            for suffix in ['devices','workorder']:
                r=client.get(c['url']+'/'+self.prefix+suffix)
                if r.status_code!=404:raise ValueError('existing unregistered business namespace cannot be adopted/reset')
            self.root.mkdir(parents=True,exist_ok=True)
            manifest={'owner':'industrial_agent_run_v1','run_id':self.run_id,'scenario_hash':digest(scenario),'scenario':scenario,
                      'databases':[self.prefix+'devices',self.prefix+'workorder'],'generation':0,'status':'initializing','reset_id':None}
            self._write(self.manifest_path,manifest)
            self._seed(manifest)
            manifest['status']='ready';self._write(self.manifest_path,manifest)
        return self.open()

    def _seed(self,manifest):
        self._write(self.root/'private_scenario.json',manifest['scenario'])
        self._write(self.root/'rng.json',{'seed':manifest['scenario'].get('seed',0),'state':random.Random(manifest['scenario'].get('seed',0)).getstate()})
        self._write(self.root/'events.json',{'consumed':[],'clock':0})
        (self.root/'feedback').mkdir(exist_ok=True)
        store=Store(self.root/'state.sqlite',ephemeral=True);store.close()
        sim=CouchSimulator(self.run_id,self.root/'private_scenario.json');sim.initialize();sim.close()
        if 'initial_workorders' in manifest['scenario']:
            from .short_workflows_20261114 import seed_workorders
            seed_workorders(self.run_id,manifest['scenario']['initial_workorders'])

    def open(self):
        if not self.manifest_path.exists():raise ValueError('run not registered')
        m=json.loads(self.manifest_path.read_text())
        if m['owner']!='industrial_agent_run_v1' or m['run_id']!=self.run_id or m['status']!='ready':raise ValueError('run registry mismatch/incomplete reset')
        c=service_config()
        with httpx.Client(auth=(c['username'],c['password']),trust_env=False,timeout=300) as client:
            for database in m['databases']:
                r=client.get(c['url']+'/'+database)
                if r.status_code!=200:raise RuntimeError('registered business database unavailable; restore saved run rather than reinitialize: '+database)
        return Store(self.root/'state.sqlite',ephemeral=True),CouchSimulator(self.run_id,self.root/'private_scenario.json')

    def reset(self,*,confirm_run_id,reset_id):
        if confirm_run_id!=self.run_id or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',reset_id):raise ValueError('exact run_id and stable reset_id required')
        if not self.manifest_path.exists():raise ValueError('unregistered reset refused')
        with self.session(),self.ownership():
            m=json.loads(self.manifest_path.read_text())
            expected=[self.prefix+'devices',self.prefix+'workorder']
            if m['owner']!='industrial_agent_run_v1' or m['run_id']!=self.run_id or m['databases']!=expected:raise ValueError('reset ownership/namespace mismatch')
            if m['reset_id']==reset_id and m['status']=='ready':return {'status':'already_reset','generation':m['generation']}
            if m['status']=='resetting' and m['reset_id']!=reset_id:raise ValueError('resume interrupted reset using original reset_id')
            if m['status']!='resetting':
                history=self.root/'history';history.mkdir(exist_ok=True)
                source=self.root/'state.sqlite'
                if source.exists():
                    store=Store(source,ephemeral=True)
                    dest=history/f"generation_{m['generation']}.sqlite"
                    if not dest.exists():store.backup(dest)
                    store.close()
                archive=history/f"generation_{m['generation']}";archive.mkdir(exist_ok=True)
                for file in self.root.iterdir():
                    if file.is_file() and file.name not in {'registration.json','state.sqlite','state.sqlite-journal','state.sqlite-wal','state.sqlite-shm'}:
                        shutil.copy2(file,archive/file.name)
                m.update(status='resetting',reset_id=reset_id,generation=m['generation']+1);self._write(self.manifest_path,m)
            c=service_config()
            with httpx.Client(auth=(c['username'],c['password']),trust_env=False,timeout=300) as client:
                for name in expected:
                    r=client.delete(c['url']+'/'+name)
                    if r.status_code not in (200,202,404):r.raise_for_status()
            for path in self.root.iterdir():
                if path.is_file() and path.name!='registration.json':path.unlink()
            feedback=self.root/'feedback'
            if feedback.exists():shutil.rmtree(feedback)
            self._seed(m);m['status']='ready';self._write(self.manifest_path,m)
            return {'status':'reset','generation':m['generation'],'run_id':self.run_id}
