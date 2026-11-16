import copy
import json
import uuid
from pathlib import Path

import httpx
import pytest

from industrial_agent.environment.run import RunEnvironment
from industrial_agent.environment.faults import FaultAdapter
from industrial_agent.environment.approved_plan import build_plan,grant_plan,run_approved_plan
from industrial_agent.evaluation import CompletionVerifier
from industrial_agent.gateway.dispatcher import Gateway,proposal,approve
from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.schemas import Action
from industrial_agent.state.protocol import record_evidence,merge_expert,wait_for_user,user_message,handoff
from industrial_agent.state.store import Store,Conflict


def new_env(responds=True,delay_ticks=0):
    env=RunEnvironment('env_check_'+uuid.uuid4().hex[:12])
    store,sim=env.initialize({'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':17,
        'responds_to_cleaning':responds,'inspection_finding':'synthetic fouling' if responds else 'synthetic obstruction','delay_ticks':delay_ticks})
    return env,store,sim


def execute(store,adapter,action,args,target=None):
    state=store.load_task('task');doc=adapter.read(target) if target else None
    p=proposal(state['asset_id'],action,args,target_id=target,expected_rev=doc['_rev'] if doc else None)
    store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,proposal=p,approval=approve(p))
    g=Gateway(store,adapter)
    try:
        op=g.prepare('task',action)
        return op,g.submit(op['operation_id'])
    finally:g.close()


def test_registered_reset_and_exact_replay():
    env,store,sim=new_env()
    initial=sim.public_state('SIM_CHILLER_01')
    store.create_task('task','SIM_CHILLER_01',list(sim.supported_actions))
    g=Gateway(store,sim)
    try:
        with pytest.raises(BlockingIOError):env.reset(confirm_run_id=env.run_id,reset_id='blocked')
        p=build_plan('SIM_CHILLER_01',initial['_rev'],[{'action':'sim_stop','arguments':{}}])
        grant_plan(store,'task',p,principal='synthetic_user');run_approved_plan(store,g,'task')
    finally:g.close()
    sim.advance('SIM_CHILLER_01',ticks=3,event_id='t1')
    (env.root/'feedback'/'test.txt').write_text('old')
    store.close();sim.close()
    with pytest.raises(ValueError):env.reset(confirm_run_id='other',reset_id='x')
    assert env.reset(confirm_run_id=env.run_id,reset_id='reset1')['status']=='reset'
    assert env.reset(confirm_run_id=env.run_id,reset_id='reset1')['status']=='already_reset'
    store,sim=env.open()
    assert sim.public_state('SIM_CHILLER_01')==initial
    assert sim.read('SIM_CHILLER_01')['industrial_operations']=={}
    assert not list((env.root/'feedback').iterdir())
    assert store.connection.execute('SELECT COUNT(*) FROM operations').fetchone()[0]==0
    assert json.loads((env.root/'events.json').read_text())=={'consumed':[],'clock':0}
    store.close();sim.close()


@pytest.mark.parametrize('bad',['baseline_20261103','../other','env_../other','', 'industrial_'])
def test_reset_invalid_namespace(bad):
    with pytest.raises(ValueError):RunEnvironment(bad)


def test_state_protocol_wrong_asset_stale_handoff_and_resume(tmp_path):
    store=Store(tmp_path/'s.sqlite',ephemeral=True);store.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(store,'task','sim_read','sample',1,{'flow':20},unit='synthetic_flow_units')
    version=store.load_task('task')['state_version']
    with pytest.raises(ValueError):merge_expert(store,'task','monitoring',{'asset_id':'OTHER','summary':'bad'},version)
    with pytest.raises(Conflict):merge_expert(store,'task','monitoring',{'asset_id':'SIM_CHILLER_01','summary':'old'},0)
    merge_expert(store,'task','monitoring',{'asset_id':'SIM_CHILLER_01','summary':'observed low flow','evidence_ids':[e['id']]},version)
    wait_for_user(store,'task','Confirm controller version?');store.close();store=Store(tmp_path/'s.sqlite',ephemeral=True)
    user_message(store,'task','MicroTech')
    assert store.load_task('task')['pending_question']['answered']
    with pytest.raises(ValueError):wait_for_user(store,'task','Confirm controller version?')
    handoff(store,'task','APPLICABILITY_UNCONFIRMED',['confirm controller revision'])
    assert store.load_task('task')['lifecycle']=='HANDOFF_PENDING'
    assert store.replay('task')==store.load_task('task')
    store.close()


def test_verified_retry_only_and_same_operation(tmp_path):
    env,store,sim=new_env();wo=CouchWorkorders(env.run_id)
    store.create_task('task','SIM_CHILLER_01',['create_workorder'])
    state=store.load_task('task');p=proposal('SIM_CHILLER_01','create_workorder',{'site_id':'MAIN','description':'retry test'})
    store.update_task('task',state['state_version'],event_id='authorize',proposal=p,approval=approve(p))
    fault=FaultAdapter(wo,env.root/'fault.json',action='create_workorder',event='before_send')
    g=Gateway(store,fault)
    try:
        op=g.prepare('task','create');assert g.submit(op['operation_id'])['status']=='failed'
        assert wo.read(op['target_id']) is None
        assert g.retry(op['operation_id'])['status']=='succeeded'
        assert len(wo.read(op['target_id'])['industrial_operations'])==1
        assert store.replay('task')==store.load_task('task')
    finally:g.close();wo.close();sim.close();store.close()


@pytest.mark.parametrize('responds',[True,False])
def test_workorder_completion_requires_actual_recovery(responds):
    env,store,sim=new_env(responds)
    permissions=list(sim.supported_actions)+['create_workorder','approve_workorder','start_workorder','close_workorder']
    store.create_task('task','SIM_CHILLER_01',permissions)
    wo=CouchWorkorders(env.run_id,completion_verifier=CompletionVerifier(store,sim))
    op,_=execute(store,wo,'create_workorder',{'site_id':'MAIN','description':'full synthetic loop'})
    target=op['target_id'];execute(store,wo,'approve_workorder',{},target);execute(store,wo,'start_workorder',{},target)
    p=build_plan('SIM_CHILLER_01',sim.public_state('SIM_CHILLER_01')['_rev'],[
        {'action':'sim_stop','arguments':{}},{'action':'sim_inspect','arguments':{'inspection':'condenser'}},
        {'action':'sim_maintenance','arguments':{'procedure':'clean_condenser'}},{'action':'sim_start','arguments':{}}])
    grant_plan(store,'task',p,principal='synthetic_user');g=Gateway(store,sim)
    try:assert run_approved_plan(store,g,'task')['execution']=='applied'
    finally:g.close()
    for i in range(3):sim.advance('SIM_CHILLER_01',ticks=1,event_id='feedback_'+str(i))
    verifier=CompletionVerifier(store,sim)
    if responds:
        cid=verifier.issue('task')
        _,result=execute(store,wo,'close_workorder',{'certificate_id':cid},target)
        assert result['status']=='succeeded' and wo.read(target)['status']=='COMP'
        assert wo.read(target)['completion_evidence']['feedback_ids']
    else:
        with pytest.raises(ValueError):verifier.issue('task')
        assert wo.read(target)['status']=='INPRG'
    wo.close();sim.close();store.close()
