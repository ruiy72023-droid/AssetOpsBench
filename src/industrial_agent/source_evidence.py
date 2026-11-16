"""Resolve historical trace evidence through an explicitly hashed registry.

This restores read-only evidence access, never a Runtime directory or database.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / 'configs/industrial/source_evidence_registry_20261113.json'
ORIGINAL_ROOT = Path('/opt/industrial-runtime/runs')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve_trace(original, *, expected_sha256=None, registry=REGISTRY):
    original = Path(original).absolute()
    if not original.is_relative_to(ORIGINAL_ROOT) or original.name != 'trace.jsonl' or '..' in original.parts:
        raise ValueError('unsafe original source trace')
    if original.is_file():
        if not original.resolve().is_relative_to(ORIGINAL_ROOT.resolve()) or original.is_symlink():
            raise ValueError('original trace escapes runtime root')
        if expected_sha256 and sha(original) != expected_sha256:
            raise ValueError('original trace hash mismatch')
        return original
    ref = json.loads(Path(registry).read_text())
    manifest_path = ROOT / ref['manifest']
    if sha(manifest_path) != ref['sha256']:
        raise ValueError('source evidence registry manifest changed')
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('status') != 'verified_isolated_source_evidence_not_runtime_restore':
        raise ValueError('source recovery is not verified')
    key = 'runs/' + original.relative_to(ORIGINAL_ROOT).as_posix()
    entry = manifest['files'].get(key)
    if not entry:
        raise ValueError('source trace not registered')
    path = Path(entry['path'])
    if not path.resolve().is_relative_to(manifest_path.parent.resolve()) or path.is_symlink():
        raise ValueError('recovered trace escapes evidence directory')
    digest = sha(path)
    if digest != entry['sha256'] or expected_sha256 and digest != expected_sha256:
        raise ValueError('recovered trace hash mismatch')
    return path

