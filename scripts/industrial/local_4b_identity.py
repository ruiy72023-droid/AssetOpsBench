"""Verify the fixed original 4B weights; adapters never change base identity."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
REVISION='3101254bbe4169895668a0e7653c3fd1f313576e'
MODEL=Path('/opt/data/private/industrial-models/Qwen3-4B')
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def verify(model):
 if Path(model).resolve()!=MODEL.resolve():raise ValueError('4B inference requires the fixed original base path')
 manifest=ROOT/'artifacts/industrial/qwen3_4b_diagnostic_20261111/official_weight_manifest.json'
 expected=json.loads(manifest.read_text());assert expected['repository']=='Qwen/Qwen3-4B' and expected['revision']==REVISION
 files={}
 for name,item in expected['weights'].items():
  path=MODEL/name
  if path.stat().st_size!=item['bytes'] or sha(path)!=item['sha256']:raise ValueError('base weight mismatch: '+name)
  files[str(path)]=item['sha256']
 for name in ['config.json','tokenizer.json','tokenizer_config.json','model.safetensors.index.json','generation_config.json']:files[str(MODEL/name)]=sha(MODEL/name)
 return files
def version(adapter=None):
 files={}
 if adapter:
  paths=sorted(Path(adapter).glob('adapter*'))
  if not any(p.suffix=='.safetensors' for p in paths):raise ValueError('missing adapter weights')
  files={p.name:sha(p) for p in paths if p.is_file()}
 return hashlib.sha256(json.dumps({'base_revision':REVISION,'adapter_files':files},sort_keys=True).encode()).hexdigest()
