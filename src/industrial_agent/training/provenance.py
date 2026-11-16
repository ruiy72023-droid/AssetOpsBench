"""Immutable base revision plus actual adapter bytes define a policy version."""
import hashlib
import json
from pathlib import Path

BASE_REVISION='70d244cc86ccca08cf5af4e1e306ecf908b1ad5e'


def policy_version(adapter=None):
    files={}
    if adapter:
        root=Path(adapter)
        paths=sorted(root.glob('adapter*'))
        if not any(p.suffix=='.safetensors' for p in paths):raise ValueError('missing adapter weights')
        for p in paths:
            if p.is_file():files[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps({'base_revision':BASE_REVISION,'adapter_files':files},sort_keys=True).encode()).hexdigest()
