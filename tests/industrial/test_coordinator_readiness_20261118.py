import copy,json
import pytest
from jsonschema import Draft202012Validator
from industrial_agent.local_sampling import generation_options
from industrial_agent.coordinator_readiness_20261118 import action_schema,validate_fields,messages,ReadinessRuntime,VERSION
from industrial_agent.schemas import Action
from industrial_agent.decision_contract import coordinator_action_schema
from industrial_agent.current_report_view_20261117 import restore

@pytest.mark.parametrize('sampling',[
 {'temperature':.6,'top_p':.95,'top_k':20,'min_p':0,'seed':73},
 {'temperature':1,'top_p':1,'top_k':0,'min_p':0,'return_action_logprobs':True},
])
def test_sampling_exactly_reaches_generate_options(sampling):
    actual=generation_options(sampling)
    assert actual['do_sample'] and all(actual[k]==sampling[k] for k in ['temperature','top_p','top_k','min_p'])

def test_greedy_explicitly_clears_inherited_generation_defaults():
    assert generation_options({})=={'do_sample':False,'temperature':None,'top_p':None,'top_k':None,'min_p':None,'repetition_penalty':1.0}

@pytest.mark.parametrize('options',[
 {'temperature':float('nan')},{'top_p':0},{'top_p':1.1},{'min_p':-1},{'top_k':1.5},
 {'seed':True},{'seed':-1},{'temperature':0,'top_k':20},
 {'temperature':.6,'return_action_logprobs':True},
 {'temperature':1,'top_k':20,'return_action_logprobs':True},
])
def test_invalid_or_unvalidated_sampling_cannot_silently_change_policy(options):
    with pytest.raises(ValueError):generation_options(options)

def base():return coordinator_action_schema(Action.model_json_schema(),[{'status':'ready_for_approval','proposal_id':'p1'}])
def a(name,**kw):return {'task_id':'task','state_version':7,'action':name,**kw}

@pytest.mark.parametrize('value',[
 a('delegate_workorder',workorder_intent='read_or_propose',proposal_id='sim_inspect(inspection=condenser)'),
 a('delegate_workorder',workorder_intent='execute_workorder',operation_id='sim_stop'),
 a('delegate_monitoring',operation_id='wait_external'),
 a('delegate_knowledge',workorder_intent='read_or_propose',result_field='proposal'),
 a('delegate_knowledge',evidence_ids=['e1']),
])
def test_actual_failure_shapes_rejected_with_field_feedback(value):
    assert list(Draft202012Validator(action_schema(base())).iter_errors(value))
    with pytest.raises(ValueError):validate_fields(value)

@pytest.mark.parametrize('value',[
 a('delegate_workorder',workorder_intent='read_or_propose',instruction='仅起草检查方案供审阅，不执行。'),
 a('delegate_workorder',workorder_intent='execute_workorder',proposal_id='p1'),
 a('delegate_workorder',workorder_intent='execute_control_plan',proposal_id='control_plan'),
 a('delegate_monitoring'),a('delegate_knowledge'),a('wait_external',ticks=3),
 a('request_approval',proposal_id='p1'),a('verify_operation',operation_id='op_real'),
 a('read_expert_result',expert_role='knowledge',result_field='proposal'),
 a('ask_user',missing_fields=['revision'],question='What revision?'),
 a('handoff',recipient_role='simulation_maintenance_engineer'),a('finish'),
])
def test_all_valid_action_routes_remain_expressible(value):
    Draft202012Validator(action_schema(base())).validate(value);validate_fields(value)

def test_source_state_history_approvals_and_all_available_actions_preserved():
    b=base();v={'task_id':'task','state_version':7,'approval':{'revoked':False,'id':'actual'},
      'expert_results':{'knowledge':{'summary':'candidate','gaps':['no inspection'],'full_result_ref':{'result_hash':'actual'}}},
      'evidence':{'e1':{'content_hash':'real','source_version':'v1','content':{'must_remain':[False,3]}}}}
    before=copy.deepcopy(v);m=messages(v,b);p=json.loads(m[-1]['content']);p.pop('action_contract_version')
    assert restore(p)==before==v
    assert action_schema(b)['properties']['action']['enum']==b['properties']['action']['enum']
    assert 'next_action' not in p
