"""Program guard tests; these are not credited as online model demos."""
import json
import uuid

import pytest
from jsonschema import validate, ValidationError

from industrial_agent.budget import Meter, BudgetExhausted
from industrial_agent.environment.events import SceneEvents
from industrial_agent.runtime import Runtime, TOOLS
from industrial_agent.schemas import Action
from industrial_agent.state.protocol import record_evidence, receive_handoff, handoff, user_message
from industrial_agent.state.store import Store
from tests.industrial.test_continuation import new_env


def test_transitive_invalidation_preserves_unrelated_work(tmp_path):
    store=Store(tmp_path/'state.sqlite',ephemeral=True)
    store.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(store,'task','read','device',1,{'flow':20})
    state=store.load_task('task')
    nodes=[{'id':'a','action':'inspect','evidence_versions':{e['id']:e['content_hash']}},
           {'id':'b','action':'maintain','dependencies':['a']},
           {'id':'unrelated','action':'catalog'}]
    store.update_task('task',state['state_version'],event_id='nodes',plan_nodes=nodes,
        hypotheses=[{'id':'h','claim':'candidate obstruction','support_ids':[e['id']]}])
    record_evidence(store,'task','read','device',2,{'flow':40})
    state=store.load_task('task')
    assert [n['status'] for n in state['plan_nodes']]==['stale','stale','pending']
    assert state['hypotheses'][0]['status']=='stale'
    assert store.replay('task')==state
    store.close()


def test_handoff_receipt_and_goal_change_keep_history(tmp_path):
    store=Store(tmp_path/'state.sqlite',ephemeral=True)
    store.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(store,'task','read','device',1,{'flow':20})
    handoff(store,'task','APPLICABILITY_UNCONFIRMED',['confirm controller'])
    hid=store.load_task('task')['handoff']['handoff_id']
    with pytest.raises(ValueError):receive_handoff(store,'task','wrong',synthetic_receipt={'synthetic':True,'receipt_id':'r'})
    receive_handoff(store,'task',hid,synthetic_receipt={'synthetic':True,'receipt_id':'r'})
    assert store.load_task('task')['lifecycle']=='HANDED_OFF'
    prior=store.load_task('task')
    store.update_task('task',prior['state_version'],event_id='old_answer',outcome={'answer':'previous goal answer'})
    user_message(store,'task','change to read only',new_goal='read only')
    state=store.load_task('task')
    assert state['goal_version']==2 and e['id'] in state['evidence']
    assert state['approval'] is None and state['plan_approval'] is None
    assert state['outcome'] is None
    store.close()


def test_semantic_event_is_once_and_private():
    env,store,sim=new_env()
    scenario=json.loads((env.root/'private_scenario.json').read_text())
    scenario['events']=[{'id':'cancel','trigger':'observation_returned','kind':'user_cancel'}]
    env._write(env.root/'private_scenario.json',scenario)
    store.create_task('task','SIM_CHILLER_01',[])
    events=SceneEvents(env,store,sim,lambda *a,**k:None)
    assert events.trigger('other')==[]
    assert len(events.trigger('observation_returned'))==1
    assert events.trigger('observation_returned')==[]
    assert store.load_task('task')['lifecycle']=='CANCELLED'
    assert 'events' not in sim.public_state('SIM_CHILLER_01')
    store.close();sim.close()


def test_external_configuration_event_invalidates_only_dependents():
    env,store,sim=new_env();store.create_task('task','SIM_CHILLER_01',[])
    initial=sim.public_state('SIM_CHILLER_01')
    state=store.load_task('task')
    store.update_task('task',state['state_version'],event_id='bind_versions',plan_nodes=[
        {'id':'device','action':'inspect','business_versions':{'SIM_CHILLER_01':initial['_rev']}},
        {'id':'dependent','action':'maintain','dependencies':['device']},
        {'id':'independent','action':'read_manual'}])
    scenario=json.loads((env.root/'private_scenario.json').read_text())
    scenario['events']=[{'id':'configuration','trigger':'plan_ready','kind':'external_device_change','changes':{'parameters':{'temperature_setpoint':8.0}}}]
    env._write(env.root/'private_scenario.json',scenario)
    events=SceneEvents(env,store,sim,lambda *a,**k:None)
    assert len(events.trigger('plan_ready'))==1 and events.trigger('plan_ready')==[]
    latest=sim.public_state('SIM_CHILLER_01')
    assert latest['configuration_version']==initial['configuration_version']+1
    assert latest['parameters']['temperature_setpoint']==8.0
    assert [n['status'] for n in store.load_task('task')['plan_nodes']]==['stale','stale','pending']
    store.close();sim.close()


def test_active_session_blocks_reset_between_tool_calls():
    env,store,sim=new_env()
    with env.session():
        with pytest.raises(BlockingIOError):env.reset(confirm_run_id=env.run_id,reset_id='active')
    assert json.loads(env.manifest_path.read_text())['generation']==0
    store.close();sim.close()


def test_shared_budget_rejects_call_before_transport(tmp_path):
    store=Store(tmp_path/'state.sqlite',ephemeral=True)
    store.create_task('task','SIM_CHILLER_01',[])
    meter=Meter(store,'task')
    meter.add(api_calls=meter.config['limits']['api_calls'])
    class NeverCalled:
        max_tokens=8192
        def chat(self,*a,**k):raise AssertionError('transport must not run')
    with pytest.raises(BudgetExhausted,match='api_calls'):meter.chat(NeverCalled(),[{'role':'user','content':'hello'}])
    assert store.load_task('task')['budget']['api_calls']==meter.config['limits']['api_calls']
    store.close()


def test_exact_tool_contracts_and_role_whitelist():
    schema=next(t['function']['parameters'] for t in TOOLS['workorder'] if t['function']['name']=='propose_workorder')
    validate({'action':'create_workorder','arguments':{'site_id':'MAIN','description':'inspection'}},schema)
    with pytest.raises(ValidationError):validate({'action':'create_workorder','arguments':{'title':'guessed'}},schema)
    for role in ['monitoring','knowledge']:
        assert all('execute' not in t['function']['name'] and 'propose' not in t['function']['name'] for t in TOOLS[role])


def test_document_view_is_lossless_by_reference_and_approval_is_bound():
    env,store,sim=new_env()
    store.create_task('task','SIM_CHILLER_01',['create_workorder'])
    env._write(env.root/'task_spec.json',{'kind':'workorder','message':'create after approval','permissions':['create_workorder']})
    content={'id':'section','title':'Flow alarm','section':'6.3.2','pdf_page':51,
             'original_text':'original condition '*2000,'tables':[{'rows':[['cause','solution']]}]}
    e=record_evidence(store,'task','search_fault_docs','section','hash',content)
    store.close();sim.close()
    runtime=Runtime(env.run_id)
    try:
        view=runtime.public_state()
        summary=view['evidence'][e['id']]['content']
        assert summary['pdf_page']==51 and 'original_text' not in summary
        assert runtime.state()['evidence'][e['id']]['content']==content
        assert runtime.execute_tool('knowledge','read_evidence',{'evidence_id':e['id']})['content']==content
        state=runtime.state()
        with pytest.raises(ValueError):runtime.dispatch(Action(task_id='task',state_version=state['state_version'],action='ask_user',question='confirm?'),state['state_version'])
        with pytest.raises(ValueError):runtime.dispatch(Action(task_id='task',state_version=state['state_version'],action='request_approval',proposal_id='invented'),state['state_version'])
    finally:runtime.close()


def test_native_expert_submission_is_validated_without_second_generation():
    env,store,sim=new_env()
    store.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'draft','message':'draft only','permissions':[]})
    store.close();sim.close()
    runtime=Runtime(env.run_id)
    try:
        result={'asset_id':'SIM_CHILLER_01','summary':'Unit test of structured submission; no observed business facts.'}
        runtime.meter.chat=lambda *a,**k:{'role':'assistant','content':None,'tool_calls':[{'id':'unit_call','type':'function','function':{'name':'submit_expert_result','arguments':json.dumps(result)}}]}
        assert runtime.expert('workorder','Test structured submission only')['summary']==result['summary']
        assert runtime.state()['expert_results']['workorder']['asset_id']=='SIM_CHILLER_01'
        user_message(runtime.store,'task','cancel',cancel=True)
        assert runtime.state()['approval'] is None and runtime.state()['plan_approval'] is None
    finally:runtime.close()


def test_wait_publishes_actual_feedback_to_next_decision_and_resume():
    env,store,sim=new_env()
    store.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'observe','permissions':[]})
    store.close();sim.close();runtime=Runtime(env.run_id)
    try:
        state=runtime.state();version=state['state_version']
        result=runtime.dispatch(Action(task_id='task',state_version=version,action='wait_external',ticks=3),version)
        assert result['simulation_time']==3
        assert [o['timestamp'] for o in result['observations']]==[1,2,3]
        assert runtime.public_state()['environment_feedback']==result
        assert result['_rev']==runtime.sim.public_state('SIM_CHILLER_01')['_rev']
        assert 'responds_to_cleaning' not in json.dumps(result)
        assert runtime.store.replay('task')==runtime.state()
    finally:runtime.close()
    runtime=Runtime(env.run_id)
    try:assert runtime.public_state()['environment_feedback']==result
    finally:runtime.close()


def test_feedback_incomplete_is_distinct_from_complete_unrestored():
    from industrial_agent.environment.simulator import feedback_window_complete,verify_recovery
    def sample(time,flow):return {'timestamp':time,'flow':flow,'quality':'valid','unit':'synthetic_flow_units','operating_mode':'RUNNING'}
    incomplete={'observations':[sample(0,20),sample(1,20),sample(1,20),sample(2,20)]}
    assert not feedback_window_complete(incomplete)
    assert not verify_recovery(incomplete)
    complete={'observations':[sample(1,20),sample(2,20),sample(3,20)]}
    assert feedback_window_complete(complete) and not verify_recovery(complete)
    restored={'observations':[sample(1,100),sample(2,100),sample(3,100)]}
    assert feedback_window_complete(restored) and verify_recovery(restored)


def test_controlled_repeated_invalid_actions_stop_after_three_without_summary(monkeypatch):
    from industrial_agent.audit import ROOT
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(ROOT/'configs/industrial/controlled_budget_20261105.yaml'))
    env,store,sim=new_env();store.close();sim.close()
    class Invalid:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=512
        def __init__(self):self.calls=0
        def chat(self,*args,**kwargs):
            self.calls+=1
            return {'role':'assistant','content':json.dumps({'action':'finish','invalid_nonce':self.calls})},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    coordinator=Invalid();r=Runtime(env.run_id,providers={role:coordinator for role in ('coordinator','monitoring','knowledge','workorder')})
    try:
        r.bootstrap_task('只读仿真观测','query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':'只读仿真观测','kind':'query'})
        state=r.run()
        assert state['lifecycle']=='BUDGET_EXHAUSTED'
        assert state['outcome']['consecutive_rejections']==3
        assert coordinator.calls==3
    finally:r.close()
