"""Require explicit frozen policy and fixture hashes before collection/admission."""
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_policy(path, expected_sha256, selected):
    path = Path(path)
    if sha(path) != expected_sha256:
        raise ValueError('split policy hash changed')
    policy = json.loads(path.read_text())
    if policy.get('schema') != 'expansion_eligibility_v2' or policy.get('unknown_task_action') != 'reject':
        raise ValueError('unsupported split policy')
    if sha(policy['report']) != policy['report_sha256']:
        raise ValueError('split report changed')
    report = json.loads(Path(policy['report']).read_text())
    for name, expected in report['frozen_inputs'].items():
        if sha(name) != expected:
            raise ValueError('frozen split input changed: ' + name)
    if sha(policy['dataset_manifest']) != policy['dataset_manifest_sha256']:
        raise ValueError('fixture manifest changed')
    manifest = json.loads(Path(policy['dataset_manifest']).read_text())
    for name, expected in manifest['hashes'].items():
        if sha(Path(policy['dataset_manifest']).parent / name) != expected:
            raise ValueError('fixture changed: ' + name)
    allowed, denied = set(policy['allowed_task_ids']), set(policy['quarantined_task_ids'])
    if allowed & denied or len(allowed | denied) != 60:
        raise ValueError('invalid split partition')
    if not selected or len(selected) != len(set(selected)) or not set(selected) <= allowed:
        raise ValueError('selection contains duplicate, quarantined or unknown task')
    return policy
