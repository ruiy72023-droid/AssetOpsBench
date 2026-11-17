import json
import pytest
from industrial_agent.coordinator_action_codec_20261117 import candidates,decode,messages
from industrial_agent.schemas import Action
from industrial_agent.decision_contract import coordinator_action_schema

def fixture():
    view={'task_id':'task','state_version':4,'goal_version':1,'lifecycle':'RUNNING','permissions':[],'asset_id':'SIM_CHILLER_01','goal':'Observe and investigate a public fault','expert_results':{},'evidence':{},'operations':{},'approval_options':[],'proposal':None,'approved_plan':None,'plan_nodes':[]}
    return view,coordinator_action_schema(Action.model_json_schema(),[])

def test_model_selects_route_and_binding_fills_only_that_route():
    view,schema=fixture();menu=candidates(view,schema);row=next(r for r in menu if r['action'] and r['action']['action']=='delegate_workorder')
    action=decode(json.dumps({'choice':row['choice']}),view,schema)
    assert action['action']=='delegate_workorder' and action['workorder_intent']=='read_or_propose'
    assert 'proposal_id' not in action and 'operation_id' not in action
    assert not any(r['action'] and r['action'].get('workorder_intent') in {'execute_workorder','execute_control_plan'} for r in menu)

@pytest.mark.parametrize('reply',['{}','{"choice":"missing"}','{"choice":"C00","proposal_id":"forged"}','{"choice":"CUSTOM"}'])
def test_invalid_model_choices_never_repaired_or_replaced(reply):
    view,schema=fixture()
    with pytest.raises((ValueError,AssertionError)):decode(reply,view,schema)

def test_custom_keeps_full_native_semantics_and_requires_same_identity():
    view,schema=fixture();native={'task_id':'task','state_version':4,'action':'wait_external','ticks':3,'instruction':'Wait for an actual external condition.'}
    assert decode(json.dumps({'choice':'CUSTOM','native_action':native}),view,schema)==native
    native['state_version']=3
    with pytest.raises(ValueError,match='identity'):decode(json.dumps({'choice':'CUSTOM','native_action':native}),view,schema)

def test_readonly_inputs_and_all_action_families_remain_accessible():
    view,schema=fixture();payload=json.loads(messages(view,schema)[-1]['content']);assert payload['current_state']==view
    assert payload['action_choices'][-1]['choice']=='CUSTOM'
    assert schema['properties']['action']['enum']==coordinator_action_schema(Action.model_json_schema(),[])['properties']['action']['enum']
    assert not {'next_action','selected_action','gold','expected'}&payload.keys()
