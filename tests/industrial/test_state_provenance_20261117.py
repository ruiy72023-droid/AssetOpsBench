import copy
import json
import pytest
from industrial_agent.state_provenance_20261117 import messages

@pytest.mark.parametrize('status,revoked', [('already_approved', False), ('ready_for_approval', False), ('stale', False), ('stale', True)])
def test_conflicting_summary_cannot_change_authorization_or_select_action(status, revoked):
    state = {'task_id':'t', 'state_version':37,
             'approval_options':[{'proposal_id':'p', 'status':status}],
             'proposal':{'id':'p', 'hash':'h'},
             'approval':{'proposal_id':'p', 'proposal_hash':'h', 'revoked':revoked},
             'expert_results':{'workorder':{'summary':'Awaiting approval; nothing executed.',
                                          'gaps':['等待批准'], 'full_result_ref':{'result_hash':'original'}}}}
    original = copy.deepcopy(state)
    schema = {'all_original_actions':['finish','request_approval','delegate_workorder','handoff']}
    body = messages(state, schema)
    payload = json.loads(body[-1]['content'])
    assert payload['current_state'] == original == state
    assert payload['source_context']['current_records']['approval'] == state['approval']
    assert not payload['source_context']['authorization_inferred']
    assert not payload['source_context']['next_action_inferred']
    assert payload['source_context']['saved_reports']['workorder']['report_state_version'] is None
    assert json.dumps(schema, ensure_ascii=False) in body[0]['content']
    payload['source_context']['current_records']['approval']['revoked'] = 'changed'
    assert state == original
