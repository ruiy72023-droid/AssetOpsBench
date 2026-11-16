"""Copy effective existing pip packages into dedicated persistent conda prefixes.

Never modifies the reference conda environment or any old environment.
Conda has already installed the exact Python runtime from local package files.
"""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,subprocess,time
from pathlib import Path

ROOT=Path('/opt/data/private/AssetOpsBench')
BASE=Path('/opt/data/private/miniconda3/envs')
OUT=ROOT/'artifacts/industrial/persistent_env_migration_20261105'
SOURCES={'app':[Path('/opt/industrial-envs/env-app/lib/python3.13/site-packages')],
         'train':[Path('/opt/data/private/miniconda3/envs/llama_v7_repro_20261005/lib/python3.10/site-packages'),Path('/opt/industrial-envs/env-train/lib/python3.10/site-packages')],
         'verl':[Path('/opt/industrial-envs/env-verl/lib/python3.10/site-packages')]}

def event(role,kind,**kw):
    row={'at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'role':role,'kind':kind,**kw}
    with (OUT/'overlay_events.jsonl').open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    print(json.dumps(row,ensure_ascii=False),flush=True)

def name_of(path):
    p=path/'METADATA'
    if not p.exists():return None
    for line in p.open():
        if line.startswith('Name: '):return line[6:].strip().lower().replace('-','_').replace('.','_')

def main():
    p=argparse.ArgumentParser();p.add_argument('--role',required=True,choices=SOURCES);p.add_argument('--finish-only',action='store_true',help='Regenerate entrypoints only after separately verifying a completed package copy.');a=p.parse_args();role=a.role
    target=BASE/('industrial-'+role);assert (target/'conda-meta/history').exists()
    assert target.resolve()==target and not (target/'migration_complete.json').exists()
    version='3.13' if role=='app' else '3.10';site=target/'lib'/('python'+version)/'site-packages';site.mkdir(exist_ok=True)
    for source in ([] if a.finish_only else SOURCES[role]):
        entries=[x for x in source.iterdir() if x.name!='__pycache__' and x.name!='pip' and not x.name.startswith('pip-')]
        source_names={name_of(x) for x in entries if x.name.endswith('.dist-info')}
        for x in list(site.glob('*.dist-info')):
            if name_of(x) in source_names:subprocess.run(['rm','-rf','--',str(x)],check=True)
        event(role,'package_layer_copy_started',source=str(source),entries=len(entries))
        # Remove an existing same-name module tree from the NEW prefix so a
        # lower-layer version cannot leave files behind. Original dirs untouched.
        for x in entries:
            dst=site/x.name
            if dst.exists() or dst.is_symlink():subprocess.run(['rm','-rf','--',str(dst)],check=True)
        subprocess.run(['cp','-a','--',*[str(x) for x in entries],str(site)],check=True)
        event(role,'package_layer_copy_finished',source=str(source))
    generate='''import importlib.metadata as m,json,sys
from pathlib import Path
from pip._vendor.distlib.scripts import ScriptMaker
maker=ScriptMaker(None,str(Path(sys.prefix)/'bin'));maker.executable=sys.executable;maker.clobber=True;maker.variants={''}
count=0
for dist in m.distributions():
 for ep in dist.entry_points:
  if ep.group=='console_scripts' and not ep.name.startswith('pip'):
   maker.make(ep.name+' = '+ep.value);count+=1
print(json.dumps({'prefix':sys.prefix,'python':sys.executable,'entrypoints':count}))
'''
    result=subprocess.run([str(target/'bin/python'),'-c',generate],check=True,text=True,stdout=subprocess.PIPE)
    event(role,'console_entrypoints_regenerated',result=json.loads(result.stdout))
    # Exact versions including inherited pip packages; package-manager pip is
    # intentionally supplied by conda, rather than old venv's bootstrap pip.
    subprocess.run([str(target/'bin/python'),'-m','pip','freeze'],stdout=(OUT/(role+'_persistent_pip_freeze.txt')).open('w'),check=True)
    event(role,'overlay_complete_pending_validation',prefix=str(target))

if __name__=='__main__':main()
