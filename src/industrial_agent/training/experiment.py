"""Immutable experiment identity and stage-specific, fail-closed readiness."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACTIVE = ROOT / 'configs/industrial/verl_active_experiment.json'


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def load_experiment(path=None):
    pointer = json.loads(Path(path or ACTIVE).read_text())
    target = ROOT / pointer['manifest']
    if sha(target) != pointer['sha256']:
        raise ValueError('experiment manifest identity changed')
    manifest = json.loads(target.read_text())
    if manifest.get('parent_manifest') and sha(ROOT/manifest['parent_manifest']) != manifest['parent_manifest_sha256']:
        raise ValueError('historical parent manifest identity changed')
    if manifest['active_routes'] != ['verl'] or manifest['base_model'] != 'Qwen3-1.7B':
        raise ValueError('only the authorized Verl 1.7B experiment can run')
    for name, digest in manifest['frozen_files'].items():
        if sha(ROOT / name) != digest:
            raise ValueError('frozen experiment file changed: ' + name)
    return manifest


def require_stage(stage, route='verl', path=None):
    experiment = load_experiment(path)
    if route not in experiment['active_routes']:
        raise ValueError('route retained for history but inactive: ' + route)
    if stage == 'sft' and experiment.get('workorder_delegation_contract') == 'state_bound_v1':
        compatibility = ROOT / experiment.get('data_contract_compatibility', '__missing_contract_compatibility__')
        if not compatibility.is_file():
            raise ValueError('formal sft blocked: workorder delegation data compatibility not accepted')
        decision = json.loads(compatibility.read_text())
        if (decision.get('status') != 'accepted' or decision.get('contract') != 'state_bound_v1'
                or decision.get('data_sha256') != experiment['data_sha256']
                or decision.get('delegate_rows_missing_intent') != 0):
            raise ValueError('formal sft blocked: workorder delegation data compatibility invalid')
    proof_path = ROOT / experiment['stage_acceptance'][stage]
    if not proof_path.exists():
        raise ValueError('formal ' + stage + ' blocked: missing empirical stage acceptance ' + str(proof_path))
    proof = json.loads(proof_path.read_text())
    if proof.get('status') != 'accepted' or proof.get('experiment_id') != experiment['experiment_id']:
        raise ValueError('stage acceptance identity/status mismatch')
    if proof.get('data_sha256') != experiment['data_sha256']:
        raise ValueError('stage acceptance data mismatch')
    requirements = {
        'sft': ['capacity_resume', 'full_reserved_output', 'current_protocol_base_dev', 'whole_task_budget_calibration'],
        'grpo': ['selected_sft_dev', 'current_api_experts', 'native_rollout_mask_logprob', 'group_policy_identity'],
        'test': ['dev_selection_locked', 'all_test_policies_locked'],
    }[stage]
    for name in requirements:
        item = proof.get('evidence', {}).get(name, {})
        target = ROOT / item.get('path', '__missing__')
        if item.get('passed') is not True or not target.is_file() or sha(target) != item.get('sha256'):
            raise ValueError('formal ' + stage + ' blocked: ' + name)
    return experiment, proof
