"""A byte-cap candidate cannot silently change token budgets or reuse stale proof."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('capacity', ROOT / 'scripts/industrial/normal_input_capacity_20261117.py')
capacity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capacity)


def package(tmp_path):
    original = {'limits': {'api_calls': 120, 'input_plus_output_tokens': 1280000},
                'generation': {'api_max_input_bytes': 96000, 'coordinator_max_new_tokens': 4096,
                               'expert_max_new_tokens': 16384}}
    reference = tmp_path / 'reference.yaml'
    reference.write_text(yaml.safe_dump(original))
    candidate = copy.deepcopy(original)
    candidate['generation']['api_max_input_bytes'] = 128000
    budget = tmp_path / 'candidate.yaml'
    budget.write_text(yaml.safe_dump(candidate))
    repair = tmp_path / 'repair.json'
    repair.write_text(json.dumps({'contexts_checked': 12, 'max_revised_bytes': 108570,
        'new_external_or_model_requests': 0, 'source_files': {}}))
    whole = tmp_path / 'whole.json'
    whole.write_text(json.dumps({'status': 'passed', 'max_request_bytes': 81849,
        'model_or_external_calls': 0, 'source_files': {}, 'cases': [
        {'program_success_reference_only': True, 'error': None,
         'requests': [{'role': r} for r in ('coordinator', 'monitoring', 'knowledge', 'workorder')]}
        for _ in range(4)]}))
    profile = {'status': 'local_candidate_for_new_exact_scope_only', 'max_input_bytes': 128000,
               'old_grants_reusable': False, 'automatic_expansion': False,
               'expert_context_replay': str(repair), 'complete_expert_reference': str(whole),
               'budget_path': str(budget), 'budget_sha256': capacity.sha(budget)}
    path = tmp_path / 'profile.json'
    def save():
        profile['files'] = {str(p): capacity.sha(p) for p in (budget, repair, whole)}
        profile['budget_sha256'] = capacity.sha(budget)
        path.write_text(json.dumps(profile))
    save()
    return path, reference, profile, save


def test_candidate_changes_only_input_bytes_and_never_authorizes_calls(tmp_path):
    path, reference, profile, save = package(tmp_path)
    budget, proof = capacity.validate_capacity(path, reference)
    assert budget == Path(profile['budget_path']) and proof['old_grants_reusable'] is False
    assert not proof.get('approved')


@pytest.mark.parametrize('field', ['api_calls', 'input_plus_output_tokens', 'expert_max_new_tokens'])
def test_candidate_cannot_expand_other_budgets_even_with_new_hashes(tmp_path, field):
    path, reference, profile, save = package(tmp_path)
    budget = Path(profile['budget_path'])
    content = yaml.safe_load(budget.read_text())
    content['limits' if field in content['limits'] else 'generation'][field] += 1
    budget.write_text(yaml.safe_dump(content))
    save()
    with pytest.raises(ValueError, match='ONLY per-request input bytes'):
        capacity.validate_capacity(path, reference)


@pytest.mark.parametrize('change', ['stale_source', 'known_oversize', 'missing_role', 'old_grant'])
def test_capacity_rejects_incomplete_or_changed_evidence(tmp_path, change):
    path, reference, profile, save = package(tmp_path)
    if change == 'old_grant':
        profile['old_grants_reusable'] = True
    elif change == 'known_oversize':
        p = Path(profile['expert_context_replay'])
        r = json.loads(p.read_text()); r['max_revised_bytes'] = 128001
        p.write_text(json.dumps(r))
    elif change == 'missing_role':
        p = Path(profile['complete_expert_reference'])
        r = json.loads(p.read_text())
        for c in r['cases']:
            c['requests'] = [request for request in c['requests'] if request['role'] != 'knowledge']
        p.write_text(json.dumps(r))
    else:
        Path(profile['expert_context_replay']).write_text('{}')
        with pytest.raises(ValueError, match='source changed'):
            capacity.validate_capacity(path, reference)
        return
    save()
    with pytest.raises(ValueError):
        capacity.validate_capacity(path, reference)
