import copy,json
from pathlib import Path
import pytest
from industrial_agent.finish_review import packet_from_snapshot,digest,observed_facts,validate_response


def fixture(proposal=None):
    work={'proposal':{'title':'Draft only'} if proposal is None else proposal,'execution':{'writes_performed':[]}}
    view={'task_id':'task','state_version':95,'authorized_goal_kind':'draft','goal':'draft only',
        'operations':{},'expert_results':{'monitoring':{},'knowledge':{},'workorder':{'summary':'draft exists',
        'full_result_ref':{'result_hash':digest(work),'available_fields':['proposal','execution']}}},'evidence':{},'permissions':[]}
    action={'task_id':'task','state_version':95,'action':'finish','lifecycle':'COMPLETED'}
    row={'source_state_version':95,'messages':[{'role':'user','content':json.dumps(view)}],'completion':json.dumps(action)}
    return row,{'expert_results':{'workorder':work}}


def test_full_original_view_preserved_and_decision_time_artifact_not_actor_read():
    r,s=fixture();p=packet_from_snapshot(r,66,s)
    assert p['original_actor_visible_state']==json.loads(r['messages'][-1]['content'])
    assert p['decision_time_available_artifact']['actor_read_not_established'] is True
    assert all(observed_facts(p).values())
    assert 'outcome' not in p and 'expected_verdict' not in p


def test_missing_draft_is_not_replaced_by_summary_or_pointer():
    r,s=fixture({});p=packet_from_snapshot(r,66,s)
    assert observed_facts(p)['saved_draft_present'] is False
    v={'row':66,'goal_kind':'draft','verdict':'acceptable','reason':'summary said so','evidence_refs':['artifact_workorder_at_decision'],'checks':observed_facts(p)}
    with pytest.raises(ValueError):validate_response({'validation':{'expected_observed_facts':observed_facts(p),'allowed_evidence_ids':['artifact_workorder_at_decision']}},{'content':json.dumps(v)})


@pytest.mark.parametrize('change',['hash','version'])
def test_future_or_mismatched_snapshot_cannot_be_used(change):
    r,s=fixture()
    if change=='hash':s['expert_results']['workorder']['proposal']={'title':'later proposal'}
    else:r['source_state_version']=96
    with pytest.raises(ValueError):packet_from_snapshot(r,66,s)
