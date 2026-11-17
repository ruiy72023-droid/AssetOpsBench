"""Validate a separately frozen input-byte candidate for a NEW normal operation."""
import copy
import hashlib
import json
from pathlib import Path
import yaml


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_capacity(profile_path, reference_budget):
    profile_path = Path(profile_path).resolve()
    profile = json.loads(profile_path.read_text())
    if (profile.get('status') != 'local_candidate_for_new_exact_scope_only'
            or profile.get('max_input_bytes') != 128000
            or profile.get('old_grants_reusable') is not False
            or profile.get('automatic_expansion') is not False):
        raise ValueError('unreviewed input capacity profile')
    for path, expected in profile['files'].items():
        if sha(path) != expected:
            raise ValueError('capacity source changed: ' + path)
    repair = json.loads(Path(profile['expert_context_replay']).read_text())
    reference = json.loads(Path(profile['complete_expert_reference']).read_text())
    for report in (repair, reference):
        for path, expected in report['source_files'].items():
            if sha(path) != expected:
                raise ValueError('capacity evidence source changed: ' + path)
    if (repair['contexts_checked'] != 12 or repair['max_revised_bytes'] > 128000
            or repair['new_external_or_model_requests'] != 0):
        raise ValueError('saved expert inputs do not fit the fixed candidate')
    roles = {r['role'] for c in reference['cases'] for r in c['requests']}
    if (reference['status'] != 'passed' or len(reference['cases']) != 4
            or not all(c['program_success_reference_only'] and c['error'] is None for c in reference['cases'])
            or roles != {'coordinator', 'monitoring', 'knowledge', 'workorder'}
            or reference['max_request_bytes'] > 128000 or reference['model_or_external_calls'] != 0):
        raise ValueError('complete expert reference verification required')
    budget = Path(profile['budget_path'])
    candidate = yaml.safe_load(budget.read_text())
    previous = yaml.safe_load(Path(reference_budget).read_text())
    normalized = copy.deepcopy(candidate)
    normalized['generation']['api_max_input_bytes'] = previous['generation']['api_max_input_bytes']
    if normalized != previous or candidate['generation']['api_max_input_bytes'] != 128000:
        raise ValueError('capacity candidate may change ONLY per-request input bytes')
    if sha(budget) != profile['budget_sha256']:
        raise ValueError('capacity budget changed')
    return budget, profile
