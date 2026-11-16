"""Actual Couch/SQLite delayed effects, with reads between accepted/applied states."""
import json
import pytest
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.decision_contract import approval_options
from industrial_agent.environment.events import SceneEvents
from industrial_agent.state.planning import validate_provenance
from .test_continuation import new_env
from .test_recovery_repairs import refresh,propose,request


@pytest.fixture
def delayed():
    env,store,sim=new_env(delay_ticks=2)
    permissions=['sim_stop','sim_inspect','sim_maintenance','sim_start']
    store.create_task('task','SIM_CHILLER_01',permissions)
    env._write(env.root/'task_spec.json',{'kind':'maintenance','message':'Only the exact approved control sequence.','permissions':permissions})
    store.close();sim.close();r=Runtime(env.run_id)
    try:yield r
    finally:r.close()


def setup_plan(r,enabled):
    r.store.owned_control_progress=enabled
    refresh(r,'monitoring');refresh(r,'knowledge');p=propose(r)
    request(r,'control_plan');r.approve_pending();return p


def dispatch(r,action,**kw):
    s=r.state();a=Action(task_id='task',state_version=s['state_version'],action=action,**kw)
    r.event('coordinator_action',action=a.model_dump(),scripted_regression=True)
    return r.dispatch(a,s['state_version'])


@pytest.mark.parametrize('enabled',[False,True])
def test_own_pending_read_reproduces_old_staleness_and_new_exact_plan_survives(delayed,enabled):
    r=delayed;p=setup_plan(r,enabled);grant=r.state()['plan_approval'].copy()
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':p['hash']})
    assert result['execution']=='submitted'
    r.execute_tool('workorder','sim_read_state',{})
    if not enabled:
        assert approval_options(r.state())[0]['status']=='stale'
        with pytest.raises(ValueError,match='stale'):validate_provenance(r.state(),p['hash'])
        return
    assert approval_options(r.state())[0]['status']=='already_approved'
    assert r.state()['plan_approval']==grant
    validate_provenance(r.state(),p['hash'])
    snapshot_nodes=[n for n in r.state()['plan_nodes'] if n['id'].startswith('approval_snapshot:'+p['hash']+':')]
    assert snapshot_nodes
    root=next(n for n in r.state()['plan_nodes'] if n.get('proposal_hash')==p['hash'])
    assert root['business_versions'][p['asset_id']]!=p['initial_rev']
    for index in range(4):
        oid=result['operation_id']
        dispatch(r,'wait_external',ticks=2)
        dispatch(r,'verify_operation',operation_id=oid)
        # A verified own receipt allows observation of its new revision.
        r.execute_tool('monitoring','sim_read_state',{})
        assert approval_options(r.state())[0]['status']=='already_approved',(index,approval_options(r.state()),r.state()['plan_approval'])
        assert r.state()['plan_progress']['index']==index+1
        # Verification records only the observed step; it never auto-executes
        # another action. The final step needs no redundant execute delegation.
        assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==index+1
        if index<3:result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':p['hash']})
    assert r.state()['plan_progress']['index']==4
    assert r.state()['approved_plan']==p and r.state()['plan_approval']==grant
    operations=r.sim.read('SIM_CHILLER_01')['industrial_operations']
    assert len(operations)==4
    assert len({oid for oid in r.state()['plan_progress']['operations']})==4
    assert all(r.store.connection.execute('select attempt_count from outbox where operation_id=?',(oid,)).fetchone()[0]==1 for oid in operations)
    # Repeated verification cannot double-advance the finished plan.
    dispatch(r,'verify_operation',operation_id=oid)
    assert r.state()['plan_progress']['index']==4
    assert len(r.state()['plan_progress']['operations'])==4


@pytest.mark.parametrize('when',['pending','verified'])
def test_external_parameter_change_still_invalidates_the_exact_grant(delayed,when):
    r=delayed;p=setup_plan(r,True)
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':p['hash']})
    r.execute_tool('workorder','sim_read_state',{})
    if when=='verified':
        dispatch(r,'wait_external',ticks=2);dispatch(r,'verify_operation',operation_id=result['operation_id'])
        r.execute_tool('monitoring','sim_read_state',{})
    scenario=json.loads((r.env.root/'private_scenario.json').read_text())
    scenario['events']=[{'id':'external_change','trigger':'external_test','kind':'external_device_change','changes':{'parameters':{'temperature_setpoint':8.0}}}]
    r.env._write(r.env.root/'private_scenario.json',scenario)
    SceneEvents(r.env,r.store,r.sim,r.event).trigger('external_test')
    assert r.state()['plan_approval']['revoked']
    with pytest.raises((ValueError,PermissionError)):
        dispatch(r,'delegate_workorder',workorder_intent='execute_control_plan',proposal_id='control_plan',instruction='Execute the previously approved plan.')
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==1


def test_stale_original_dependencies_cannot_be_snapshotted_as_approved(delayed):
    r=delayed;r.store.owned_control_progress=True
    refresh(r,'monitoring');refresh(r,'knowledge');p=propose(r)
    state=r.state();nodes=state['plan_nodes'];next(n for n in nodes if n.get('proposal_hash')==p['hash'])['status']='stale'
    r.store.update_task('task',state['state_version'],event_id='make_stale',plan_nodes=nodes)
    from industrial_agent.environment.approved_plan import grant_plan
    with pytest.raises(ValueError,match='stale'):grant_plan(r.store,'task',p,principal='test')


def test_revoked_unexecuted_plan_requires_fresh_grant_and_has_unique_snapshot_nodes(delayed):
    r=delayed;p=setup_plan(r,True);s=r.state();grant={**s['plan_approval'],'revoked':True}
    r.store.update_task('task',s['state_version'],event_id='revoke_before_effect',plan_approval=grant)
    with pytest.raises((ValueError,PermissionError)):
        dispatch(r,'delegate_workorder',workorder_intent='execute_control_plan',proposal_id='control_plan',instruction='Execute the previously approved plan.')
    fresh=propose(r);assert fresh['hash']==p['hash']
    request(r,'control_plan');r.approve_pending()
    nodes=r.state()['plan_nodes'];assert len(nodes)==len({n['id'] for n in nodes})
    assert not r.state()['plan_approval']['revoked']
    assert not r.sim.read('SIM_CHILLER_01')['industrial_operations']
