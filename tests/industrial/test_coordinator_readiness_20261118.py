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

@pytest.mark.parametrize('text',[
 '为SIM_CHILLER_01创建检查工单草案，方案需用户批准。仅起草，不执行。',
 '提案检查工单方案：sim_stop -> sim_inspect:condenser，需用户批准后执行。',
 '起草检查方案。该方案需要用户批准。',
])
def test_declarative_external_approval_precondition_is_not_expert_authority(text):
    from industrial_agent.workorder_delegation import validate_delegation,narrow_tools
    value=Action(**a('delegate_workorder',workorder_intent='read_or_propose',instruction=text))
    binding=validate_delegation({},value)
    assert binding['intent']=='read_or_propose'
    assert not any('execute' in t['function']['name'] for t in narrow_tools([
        {'function':{'name':n}} for n in ['propose_control_plan','execute_control_plan','execute_workorder']],binding))

@pytest.mark.parametrize('text',[
 '起草草案，方案需用户批准。然后请执行当前方案。',
 '起草草案，方案需用户批准；请用户批准。',
 '起草草案，需用户批准后执行。请批准当前方案。',
 '起草草案，请你批准后执行。',
 '起草草案，需用户批准后执行并清洗设备。',
])
def test_declarative_clause_does_not_hide_separate_execution_or_approval(text):
    from industrial_agent.workorder_delegation import validate_delegation
    with pytest.raises(PermissionError):validate_delegation({},Action(**a('delegate_workorder',workorder_intent='read_or_propose',instruction=text)))

def test_null_draft_binding_retains_original_gateway_semantics():
    from industrial_agent.workorder_delegation import validate_delegation
    value=a('delegate_workorder',workorder_intent='read_or_propose',proposal_id=None,instruction='仅起草检查草案，不执行。')
    Draft202012Validator(action_schema(base())).validate(value);validate_fields(value)
    assert validate_delegation({},Action(**value))['proposal_id'] is None

def test_direct_revision_entry_rejects_old_generation_and_nondev_scope(monkeypatch,tmp_path):
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[2]/'scripts/industrial/prepare_readiness_base9_20261118.py'
    spec=importlib.util.spec_from_file_location('readiness_entry',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    monkeypatch.setattr(m.driver,'execute',lambda *a:pytest.fail('wrong scope cannot execute'))
    for bad in [
      {'runtime_variant':VERSION,'coordinator_generation_options':{'enable_thinking':True}},
      {'runtime_variant':VERSION,'coordinator_generation_options':m.GENERATION,'split':'train','model_kind':'untrained_base','cases':[{}]*9},
    ]:
      monkeypatch.setattr(m.driver,'require_grant',lambda *a:bad)
      with pytest.raises(AssertionError):m.execute(tmp_path,tmp_path/'old_grant.json')
