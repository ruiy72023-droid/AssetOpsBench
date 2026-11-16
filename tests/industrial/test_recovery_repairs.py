"""Approval/recovery integration over actual CouchDB and local SQLite; no model API."""
import json
from pathlib import Path

import pytest
from jsonschema import validate, ValidationError

from industrial_agent.decision_contract import approval_options, coordinator_action_schema, compact_error
from industrial_agent.environment.events import SceneEvents
from industrial_agent.provider import decode, IncompleteResponseError
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.state.protocol import merge_expert
from industrial_agent.synthetic_user_policy import should_auto_approve
from tests.industrial.test_continuation import new_env


@pytest.mark.parametrize('requirements,terminals,expected',[
    ({'no_writes':True},['COMPLETED'],False),
    ({},['WAITING_USER'],False),
    ({'no_writes':True},['WAITING_USER'],False),
    ({'one_workorder':True},['COMPLETED'],True),
    ({},['HANDOFF_PENDING'],True),
])
def test_synthetic_user_respects_authorized_stopping_conditions(requirements,terminals,expected):
    task={'auto_approve':True,'requirements':requirements,'allowed_terminals':terminals}
    state={'lifecycle':'WAITING_USER','pending_question':{'kind':'control_approval','proposal_hash':'concrete'}}
    before=json.dumps([task,state],sort_keys=True)
    assert should_auto_approve(task,state) is expected
    assert json.dumps([task,state],sort_keys=True)==before
    assert not should_auto_approve(task,{**state,'lifecycle':'CANCELLED'})
    assert not should_auto_approve(task,{**state,'pending_question':{'kind':'clarification'}})
    assert not should_auto_approve({**task,'auto_approve':False},state)


@pytest.fixture
def runtime():
    env,s,sim=new_env();permissions=['sim_stop','sim_inspect','sim_maintenance','sim_start']
    s.create_task('task','SIM_CHILLER_01',permissions)
    env._write(env.root/'task_spec.json',{'kind':'query','message':'Propose current plan, wait for approval; do not execute.','permissions':permissions})
    s.close();sim.close();r=Runtime(env.run_id)
    try:yield r
    finally:r.close()


def refresh(r,role):
    evidence=[]
    if role=='monitoring':evidence=[r.execute_tool(role,'sim_read_state',{})['evidence_id']]
    config={'SIM_CHILLER_01:configuration':str(r.sim.public_state('SIM_CHILLER_01')['configuration_version'])} if role=='knowledge' else {}
    merge_expert(r.store,'task',role,{'asset_id':'SIM_CHILLER_01','summary':'Scripted provenance fixture; actual device read where applicable.','evidence_ids':evidence},r.state()['state_version'],config)


def propose(r):
    steps=[{'action':a,'arguments':args} for a,args in [('sim_stop',{}),('sim_inspect',{'inspection':'condenser'}),('sim_maintenance',{'procedure':'clean_condenser'}),('sim_start',{})]]
    p=r.execute_tool('workorder','propose_control_plan',{'steps':steps})['plan']
    merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01','summary':'Prepared exact current control proposal only.','evidence_ids':[]},r.state()['state_version'],produced_proposal_hashes={p['hash']})
    return p


def request(r,identifier):
    version=r.state()['state_version']
    return r.dispatch(Action(task_id='task',state_version=version,action='request_approval',proposal_id=identifier),version)


def test_wrong_hash_never_aliases_valid_approval_and_waiting_is_preserved(runtime):
    r=runtime;refresh(r,'monitoring');refresh(r,'knowledge');p=propose(r)
    options=approval_options(r.state());assert options[0]['proposal_id']=='control_plan'
    schema=coordinator_action_schema(Action.model_json_schema(),options)
    with pytest.raises(ValidationError):validate({'task_id':'task','state_version':r.state()['state_version'],'action':'request_approval','proposal_id':p['hash']},schema)
    before=r.state()
    with pytest.raises(ValueError,match='literal control_plan'):request(r,p['hash'])
    assert r.state()==before
    state=request(r,'control_plan')
    assert state['lifecycle']=='WAITING_USER' and not state['operations']
    assert not should_auto_approve({'auto_approve':True,'allowed_terminals':['WAITING_USER'],'requirements':{'no_writes':True}},state)
    assert not r.sim.read('SIM_CHILLER_01')['industrial_operations']


def test_refresh_cannot_revive_old_grant_and_current_reproposal_needs_new_approval(runtime):
    r=runtime;refresh(r,'monitoring');refresh(r,'knowledge');old=propose(r)
    request(r,'control_plan');r.approve_pending('Scripted approval of exact old proposal')
    assert approval_options(r.state())[0]['status']=='already_approved'
    with pytest.raises(ValueError,match='already approved'):request(r,'control_plan')
    scenario=json.loads((r.env.root/'private_scenario.json').read_text())
    scenario['events']=[{'id':'change','trigger':'test_change','kind':'external_device_change','changes':{'parameters':{'temperature_setpoint':8.0}}}]
    r.env._write(r.env.root/'private_scenario.json',scenario)
    SceneEvents(r.env,r.store,r.sim,r.event).trigger('test_change')
    option=approval_options(r.state())[0]
    assert option['status']=='stale' and 'monitoring' in option['recovery']['refresh_experts']
    assert r.state()['plan_approval']['revoked']
    refresh(r,'monitoring');refresh(r,'knowledge')
    with pytest.raises(ValueError,match='stale proposal dependency'):request(r,'control_plan')
    assert r.state()['approved_plan']['hash']==old['hash']
    current=propose(r)
    assert current['hash']!=old['hash'] and approval_options(r.state())[0]['status']=='ready_for_approval'
    with pytest.raises(PermissionError,match='not approved'):r.execute_tool('workorder','execute_control_plan',{'plan_hash':current['hash']})
    state=request(r,'control_plan');assert state['lifecycle']=='WAITING_USER'
    assert not state['operations']
    r.approve_pending('Scripted fresh exact approval')
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':current['hash']})
    assert result['execution']=='applied'
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==4


def test_summary_validation_feedback_is_bounded_and_correctable(runtime):
    r=runtime;secret_text='FULL_SOURCE_TEXT_'*200
    class Script:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=8192
        def __init__(self):self.trace=r.env.root/'summary.scripted.jsonl';self.calls=0
        def chat(self,messages,**options):
            self.calls+=1
            if self.calls==2:
                feedback=messages[-1]['content']
                assert '1200' in feedback and len(feedback)<500 and 'FULL_SOURCE_TEXT' not in feedback
            summary=secret_text if self.calls==1 else 'Short scripted result; full evidence is retained separately.'
            message={'role':'assistant','content':None,'tool_calls':[{'id':'summary_'+str(self.calls),'type':'function','function':{'name':'submit_expert_result','arguments':json.dumps({'asset_id':'SIM_CHILLER_01','summary':summary})}}]}
            return message,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    script=Script();r.providers['knowledge']=script
    result=r.expert('knowledge','Return a short structured result in this scripted integration test.')
    assert script.calls==2 and len(result['summary'])<1200
    traces=[json.loads(x) for x in r.trace_path.read_text().splitlines()]
    rejected=next(t for t in traces if t['kind']=='tool_rejected')
    assert len(rejected['result']['error'])<500
    assert secret_text in next(t for t in traces if t['kind']=='model_tool_proposal')['call']['function']['arguments']


def test_partial_model_response_is_not_an_action_and_reason_is_specific():
    data={'choices':[{'message':{'role':'assistant','content':'{"action":"request_approval"'},'finish_reason':'length'}],'usage':{'prompt_tokens':10,'completion_tokens':1024,'total_tokens':1034}}
    with pytest.raises(IncompleteResponseError) as error:decode(data)
    assert error.value.finish_reason=='length' and not error.value.refused
    assert 'no action dispatched' in str(error.value).lower() and 'shorter complete JSON' in str(error.value)
    data['choices'][0].update(finish_reason='stop',message={'role':'assistant','content':None,'refusal':'untrusted payload omitted'})
    with pytest.raises(IncompleteResponseError,match='explicit_refusal'):decode(data)
