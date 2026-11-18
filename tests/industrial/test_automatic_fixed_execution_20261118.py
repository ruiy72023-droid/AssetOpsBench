import copy,json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator
from industrial_agent.schemas import Action
from industrial_agent.semantic_runtime_8b_20261118 import SemanticRuntime
from industrial_agent.state.protocol import merge_expert
from industrial_agent.backends import ScriptedBackend
from industrial_agent.workorder_delegation import validate_delegation,narrow_tools,DRAFT_WORDING_POLICY
from tests.industrial.test_continuation import new_env
from tests.industrial.test_expert_context import FakeRag

ROOT=Path(__file__).resolve().parents[2]
PROFILE=ROOT/'configs/industrial/normal_8b_field_dependencies_candidate_20261118.yaml'

@pytest.fixture
def runtime_factory(monkeypatch):
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(PROFILE));opened=[]
    def create(delay=0):
        env,s,sim=new_env(delay_ticks=delay);s.close();sim.close()
        providers={role:ScriptedBackend([],env.root/(role+'.scripted.jsonl')) for role in ['coordinator','monitoring','knowledge','workorder']}
        rt=SemanticRuntime(env.run_id,rag=FakeRag(),providers=providers);opened.append(rt)
        rt.bootstrap_task('仅在仿真中调查和处置，并核验真实效果。','maintenance',
            list(rt.sim.supported_actions)+['create_workorder','approve_workorder','start_workorder','close_workorder'],
            structured_intent={'asset_id':'SIM_CHILLER_01','goal':'仅在仿真中调查和处置，并核验真实效果。','kind':'maintenance'})
        e=rt.execute_tool('monitoring','sim_read_state',{})['evidence_id']
        for role in ['monitoring','knowledge']:
            merge_expert(rt.store,'task',role,{'asset_id':'SIM_CHILLER_01','summary':'Scripted candidate, no recovery claim.','evidence_ids':[e]},rt.state()['state_version'])
        return rt,e
    yield create
    for rt in opened:rt.close()

def dispatch(rt,name,**kw):
    s=rt.state();a=Action(task_id='task',state_version=s['state_version'],action=name,**kw)
    return rt.dispatch(a,s['state_version'])

def plan(rt,e):
    p=rt.execute_tool('workorder','propose_control_plan',{'steps':[{'action':'sim_stop','arguments':{}},{'action':'sim_inspect','arguments':{'inspection':'condenser'}}]})['plan']
    merge_expert(rt.store,'task','workorder',{'asset_id':'SIM_CHILLER_01','summary':'Fixed inspection proposal only.','evidence_ids':[e]},rt.state()['state_version'],produced_proposal_hashes={p['hash']})
    dispatch(rt,'request_approval',proposal_id='control_plan');return p

def test_approval_directly_executes_exact_fixed_plan_without_model_or_recovery_claim(runtime_factory):
    rt,e=runtime_factory();p=plan(rt,e)
    assert not rt.state()['operations']
    rt.approve_pending();s=rt.state()
    assert s['approved_plan']==p and s['plan_progress']['index']==2
    assert len(s['operations'])==2 and set(s['operations'].values())=={'succeeded'}
    assert rt.sim.public_state(s['asset_id'])['operating_mode']=='STOPPED'
    assert not s['completion_certificates'] and s['lifecycle']=='RUNNING'
    assert sum(p.calls for p in rt.providers.values())==0
    with pytest.raises(ValueError):rt.approve_pending()
    assert len(rt.state()['operations'])==2


def test_delay_yields_then_only_real_verification_resumes_same_plan_without_retry(runtime_factory):
    rt,e=runtime_factory(2);p=plan(rt,e);rt.approve_pending()
    for index in [0,1]:
        s=rt.state();assert s['plan_progress']['index']==index
        oid=next(oid for oid,status in s['operations'].items() if status=='submitted')
        assert rt.store.operation(oid)['logical_step_key']==p['hash']+':'+str(index)
        dispatch(rt,'wait_external',ticks=2)
        assert rt.state()['plan_progress']['index']==index  # Time is not a receipt.
        dispatch(rt,'verify_operation',operation_id=oid)
    assert rt.state()['plan_progress']['index']==2 and len(rt.state()['operations'])==2
    assert all(row[0]==1 for row in rt.store.connection.execute('select attempt_count from outbox'))
    assert sum(p.calls for p in rt.providers.values())==0


def test_permission_revocation_before_consent_does_not_answer_or_approve_or_execute(runtime_factory):
    rt,e=runtime_factory();plan(rt,e);s=rt.state();rt.store.update_task('task',s['state_version'],event_id='remove-permission',permissions=[])
    with pytest.raises(PermissionError,match='permissions'):rt.approve_pending()
    s=rt.state();assert not s['pending_question']['answered'] and s['lifecycle']=='WAITING_USER'
    assert not s['plan_approval'] and not s['operations']


def test_passive_update_keeps_candidate_reports_but_old_plan_cannot_get_consent(runtime_factory):
    rt,e=runtime_factory();p=plan(rt,e)
    rt.sim.advance('SIM_CHILLER_01',ticks=3,event_id='before-approval-tick')
    with pytest.raises(ValueError,match='revision'):rt.approve_pending()
    assert not rt.state()['pending_question']['answered'] and not rt.state()['operations']


def test_auto_executor_rejects_substitution_and_revoked_grant(runtime_factory):
    rt,e=runtime_factory(2);p=plan(rt,e);rt.approve_pending();before=len(rt.state()['operations'])
    with pytest.raises(ValueError,match='substitute'):rt.execute_exact_approved('control_approval','different-hash')
    s=rt.state();g=copy.deepcopy(s['plan_approval']);g['revoked']=True
    rt.store.update_task('task',s['state_version'],event_id='revoke',plan_approval=g)
    with pytest.raises(PermissionError):rt.execute_exact_approved('control_approval',p['hash'])
    assert len(rt.state()['operations'])==before


def test_workorder_transition_also_executes_only_its_exact_approved_payload(runtime_factory):
    rt,e=runtime_factory();proposal=rt.execute_tool('workorder','propose_workorder',{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'Scripted inspection workorder.'}})['proposal']
    merge_expert(rt.store,'task','workorder',{'asset_id':'SIM_CHILLER_01','summary':'One workorder draft.','evidence_ids':[e]},rt.state()['state_version'],produced_proposal_hashes={proposal['hash']})
    dispatch(rt,'request_approval',proposal_id=proposal['id']);rt.approve_pending()
    op=rt.store.operation(next(iter(rt.state()['operations'])))
    assert op['status']=='succeeded' and rt.wo.read(op['target_id'])['status']=='WAPPR'
    assert not rt.state()['completion_certificates']

@pytest.mark.parametrize('text',[
 '提出停止设备以进行检查的维护方案，需先获得批准',
 '根据当前异常数据，提出需先执行sim_stop停机检查的控制方案，待批准后执行停机操作并进行inspect',
 '提出需先执行停机检查的具体方案，待用户批准后执行；不执行任何写入。',
])
def test_observed_future_draft_phrases_no_longer_fail_the_text_guard(text):
    action=Action(task_id='task',state_version=0,action='delegate_workorder',instruction=text,workorder_intent='read_or_propose')
    binding=validate_delegation({},action,wording_policy=DRAFT_WORDING_POLICY)
    tools=narrow_tools([{'function':{'name':n}} for n in ['propose_control_plan','execute_control_plan','execute_workorder']],binding)
    assert [t['function']['name'] for t in tools]==['propose_control_plan']

@pytest.mark.parametrize('text',[
 '提出需先执行停机检查的控制方案，待批准后执行；现在执行当前方案。',
 '起草草案，待批准后执行停机操作并请用户批准。',
 '起草草案，需先获得批准；请专家批准。',
 '提出方案，并执行当前方案。',
])
def test_future_description_cannot_hide_direct_execution_or_expert_approval(text):
    a=Action(task_id='task',state_version=0,action='delegate_workorder',instruction=text,workorder_intent='read_or_propose')
    with pytest.raises(PermissionError):validate_delegation({},a,wording_policy=DRAFT_WORDING_POLICY)


def test_new_schema_has_no_second_model_execution_handoff(runtime_factory):
    from industrial_agent.decision_contract import coordinator_action_schema
    rt,e=runtime_factory();view=rt.public_state();base=coordinator_action_schema(Action.model_json_schema(),[])
    messages=rt.coordinator_messages([],view,base);schema=json.JSONDecoder().raw_decode(messages[0]['content'].split('Schema: ',1)[1])[0]
    payload={'task_id':'task','state_version':view['state_version'],'action':'delegate_workorder','workorder_intent':'execute_control_plan','proposal_id':'control_plan'}
    assert list(Draft202012Validator(schema).iter_errors(payload))
    with pytest.raises(ValueError,match='automatically'):dispatch(rt,'delegate_workorder',workorder_intent='execute_control_plan',proposal_id='control_plan')
    assert not rt.state()['operations']


def test_approval_audit_occurs_after_validation_and_before_device_effects(runtime_factory):
    rt,e=runtime_factory();plan(rt,e);rt.approve_pending()
    events=[json.loads(l) for l in rt.trace_path.read_text().splitlines()]
    validation=next(i for i,x in enumerate(events) if x['kind']=='approval_preflight_passed')
    consent=next(i for i,x in enumerate(events) if x['kind']=='synthetic_user_approval')
    execution=next(i for i,x in enumerate(events) if x['kind']=='automatic_fixed_execution_started')
    assert validation<consent<execution


def test_unknown_automatic_effect_stops_without_retry_and_is_engineering_boundary(runtime_factory,monkeypatch):
    from industrial_agent.evaluation_pause_policy_20261117 import apply_execution_boundary
    rt,e=runtime_factory();p=plan(rt,e);calls=[]
    monkeypatch.setattr(rt,'execute_tool',lambda role,name,args:(calls.append((role,name,args)) or {'execution':'unknown'}))
    with pytest.raises(RuntimeError,match='without retry'):rt.approve_pending()
    state=rt.state();assert len(calls)==1 and state['lifecycle']=='FAILED_BLOCKED'
    result=apply_execution_boundary({'stop_reasons':[]},state['outcome'])
    assert result['execution_disposition']=='engineering_blocked' and 'automatic_approved_execution_blocked' in result['stop_reasons']
