"""Verify locally downloaded original 8B files, including official shard hashes."""
import hashlib,json
from pathlib import Path
from local_4b_identity import sha
MODEL=Path('/opt/data/private/Qwen3-8B/b968826d9c46dd6066d109eabc6255188de91218')
REVISION='b968826d9c46dd6066d109eabc6255188de91218'
def verify(model):
    if Path(model).resolve()!=MODEL.resolve():raise ValueError('8B requires fixed original model path')
    manifest=MODEL/'download_manifest.json';expected=json.loads(manifest.read_text())
    if expected['repo']!='Qwen/Qwen3-8B' or expected['revision']!=REVISION:raise ValueError('8B identity mismatch')
    files={str(manifest):sha(manifest)};shards=0
    for item in expected['files']:
        name=item['file'];p=MODEL/name
        if p.stat().st_size!=item['size'] or sha(p)!=item['sha256']:raise ValueError('8B file mismatch: '+name)
        if name.endswith('.safetensors'):
            if item.get('official_sha256')!=item['sha256']:raise ValueError('8B shard lacks matching official SHA')
            shards+=1
        files[str(p)]=item['sha256']
    if shards!=5:raise ValueError('8B shard count mismatch')
    return files

def version():
    return hashlib.sha256(json.dumps({'base_revision':REVISION,'adapter_files':{}},sort_keys=True).encode()).hexdigest()
