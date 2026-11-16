import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/industrial'))
from audit_public_input_scope_v2_20261114 import public_input_issues
from industrial_agent.state.store import digest


def fixture():
    entry = {'plan_hash': 'p', 'previous_plan_hash': None, 'event': 'proposed',
             'record_sha256': 'r', 'approval_id': None, 'approval_revoked_at_record': None,
             'completed_step_count': 0, 'operation_ids': []}
    state = {'control_plan_lineage': [entry]}
    records = {digest(entry): {'entry': copy.deepcopy(entry), 'state_version': 10}}
    return state, records


def check(state, records, version=11):
    return public_input_issues([{'role': 'user', 'content': json.dumps(state)}],
                               records=records, state_version=version)


def test_backed_public_history_is_allowed_without_changing_input():
    state, records = fixture()
    original = copy.deepcopy(state)
    assert check(state, records) == []
    assert state == original


def test_future_and_unbacked_history_are_rejected():
    state, records = fixture()
    assert check(state, records, version=9) == ['unbacked_or_future_public_lineage']
    state['control_plan_lineage'][0]['operation_ids'] = ['forged']
    assert check(state, records) == ['unbacked_or_future_public_lineage']


def test_private_fields_and_unrelated_event_remain_rejected():
    state, records = fixture()
    state.update(scenario={'event': 'after_commit'}, future_events=[])
    issues = check(state, records)
    assert any(s.endswith('.scenario.event') for s in issues)
    assert any(s.endswith('.future_events') for s in issues)
    state, records = fixture()
    state['other'] = {'event': 'proposed'}
    assert any(s.endswith('.other.event') for s in check(state, records))


def test_extra_fields_and_private_event_cannot_use_exception():
    state, records = fixture()
    state['control_plan_lineage'][0]['query_failures'] = -1
    assert check(state, records) == ['invalid_public_lineage_schema']
    state, records = fixture()
    state['control_plan_lineage'][0]['event'] = 'after_commit'
    assert check(state, records) == ['invalid_public_lineage_event']
