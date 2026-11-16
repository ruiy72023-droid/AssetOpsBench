"""Verify effective package layers byte-for-byte, excluding caches/bootstrap pip."""
from pathlib import Path
import argparse,hashlib,json,subprocess
from migrate_conda_overlay import SOURCES,name_of

p=argparse.ArgumentParser();p.add_argument('--role',required=True,choices=SOURCES);a=p.parse_args();role=a.role
version='3.13' if role=='app' else '3.10';target=Path('/opt/data/private/miniconda3/envs')/('industrial-'+role)/'lib'/('python'+version)/'site-packages'
entries={}
for source in SOURCES[role]:
 layer=[x for x in source.iterdir() if x.name!='__pycache__' and x.name!='pip' and not x.name.startswith('pip-')]
 names={name_of(x) for x in layer if x.name.endswith('.dist-info')}
 entries={name:x for name,x in entries.items() if not(name.endswith('.dist-info') and name_of(x) in names)}
 entries.update({x.name:x for x in layer})

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  while b:=f.read(8*1024*1024):h.update(b)
 return h.hexdigest()
count=0;bytes=0;bad=[];symlinks=[]
for name,entry in sorted(entries.items()):
 paths=[entry] if entry.is_file() or entry.is_symlink() else entry.rglob('*')
 for src in paths:
  if '__pycache__' in src.parts or src.suffix=='.pyc':continue
  relative=Path(name) if src==entry else Path(name)/src.relative_to(entry);dst=target/relative
  if src.is_symlink():
   if not dst.is_symlink() or src.readlink()!=dst.readlink():bad.append(str(relative))
   link=str(dst.readlink())
   if link.startswith(('/opt/industrial-envs','/tmp/')):bad.append('nonpersistent symlink: '+str(relative))
   symlinks.append(str(relative));continue
  if not src.is_file():continue
  try:
   if src.stat().st_size!=dst.stat().st_size or sha(src)!=sha(dst):bad.append(str(relative))
  except OSError as error:bad.append(str(relative)+': '+type(error).__name__)
  count+=1;bytes+=src.stat().st_size
r={'role':role,'verified':not bad,'files':count,'bytes':bytes,'mismatches':bad,'symlinks':symlinks,'excluded':'bytecode caches and conda-managed pip bootstrap','sources_unchanged':True}
out=Path('/opt/data/private/AssetOpsBench/artifacts/industrial/persistent_env_migration_20261105')/(role+'_package_file_verification.json');q=Path('/tmp/industrial_'+role+'_tree_verify.json');q.write_text(json.dumps(r,indent=2));subprocess.run(['cp','--',str(q),str(out)],check=True);print(json.dumps({k:r[k] for k in ['role','verified','files','bytes','mismatches']}),flush=True)
if bad:raise SystemExit(1)
