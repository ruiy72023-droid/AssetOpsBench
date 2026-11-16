"""Real delayed inspection, additional waits, and exact approved continuation."""
import pytest
import json
from pathlib import Path

from .test_owned_control_progress_20261114 import delayed,setup_plan,dispatch
from industrial_agent.decision_contract import approval_options
from industrial_agent.runtime import Runtime


@pytest.fixture
def own_wait(delayed,monkeypatch):
    r=delayed
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(Path(__file__).resolve().parents[2]/'configs/industrial/controlled_teacher_diversity_v6_20261114.yaml'))
    r.store.owned_time_progress=True
    from industrial_agent.state.owned_time_progress_20261114 import record_tick
    r.sim.owned_transition_callback=lambda transition:record_tick(r.store,r.state(),transition)
    return r


def inspect_then_wait(r):
    plan=setup_plan(r,True)
    for _ in range(2):
        result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
        dispatch(r,'wait_external',ticks=2)
        dispatch(r,'verify_operation',operation_id=result['operation_id'])
    assert r.state()['plan_progress']['index']==2
    return plan


def started_workorder(r):
    from .test_recovery_repairs import request
    from industrial_agent.state.protocol import merge_expert
    s=r.state()
    r.store.update_task('task',s['state_version'],event_id='workorder_permissions',
        permissions=s['permissions']+['create_workorder','approve_workorder','start_workorder'])
    r.meter.config['generation']['workorder_observation_policy']='acknowledged_document_v1'
    target=None;result=None
    for action in ['create_workorder','approve_workorder','start_workorder']:
        listing=r.execute_tool('workorder','list_workorders',{})
        merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01',
            'summary':'Actual current workorder before proposing the next transition.',
            'evidence_ids':[listing['evidence_id']]},r.state()['state_version'])
        args={'action':action,'arguments':{'site_id':'MAIN','description':'Regression: own start receipt'} if target is None else {}}
        if target:args['target_id']=target
        proposal=r.execute_tool('workorder','propose_workorder',args)['proposal']
        merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01',
            'summary':'Canonical proposal only.','evidence_ids':[listing['evidence_id']]},
            r.state()['state_version'],produced_proposal_hashes={proposal['hash']})
        request(r,proposal['id']);r.approve_pending()
        result=r.execute_tool('workorder','execute_workorder',{'proposal_id':proposal['id']})
        assert result['status']=='succeeded'
        target=result['target_id']
    return target,result


def test_own_workorder_start_ack_updates_revision_before_control_approval(own_wait):
    r=own_wait;target,result=started_workorder(r)
    actual=r.wo.read(target)
    assert actual['status']=='INPRG'
    assert r.state()['business_versions'][target]==actual['_rev']
    assert r.state()['evidence'][result['business_observation_evidence_id']]['content']==actual


def started_workorder_plan(r):
    from .test_recovery_repairs import refresh,propose,request
    from industrial_agent.state.protocol import merge_expert
    target,result=started_workorder(r);r.store.owned_control_progress=True
    refresh(r,'monitoring');refresh(r,'knowledge');plan=propose(r)
    merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01',
        'summary':'Exact control proposal based on the actual started workorder.',
        'evidence_ids':[result['business_observation_evidence_id']]},r.state()['state_version'],
        produced_proposal_hashes={plan['hash']})
    request(r,'control_plan');r.approve_pending()
    return target,result,plan


def test_late_workorder_list_after_delayed_clean_does_not_revoke_original_grant(own_wait):
    r=own_wait;target,wo,plan=started_workorder_plan(r);grant=r.state()['plan_approval'].copy()
    for index in range(4):
        result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
        dispatch(r,'wait_external',ticks=3)
        r.execute_tool('workorder','list_workorders',{})
        assert r.state()['plan_approval']==grant
        dispatch(r,'verify_operation',operation_id=result['operation_id'])
        assert r.state()['plan_progress']['index']==index+1
    assert r.state()['approved_plan']==plan
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==4


@pytest.mark.parametrize('observation',['list','verify_historical_receipt'])
def test_external_workorder_revision_with_same_status_still_revokes(own_wait,observation):
    r=own_wait;target,wo,plan=started_workorder_plan(r)
    doc=r.wo.read(target);doc['external_audit_marker']='genuine external revision, still INPRG'
    from urllib.parse import quote
    r.wo.client.put(quote(target,safe=''),json=doc).raise_for_status()
    if observation=='list':r.execute_tool('workorder','list_workorders',{})
    else:dispatch(r,'verify_operation',operation_id=wo['operation_id'])
    assert r.state()['plan_approval']['revoked']
    with pytest.raises((ValueError,PermissionError)):
        r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
    assert not r.sim.read('SIM_CHILLER_01')['industrial_operations']


def test_workorder_observation_survives_runtime_restart(own_wait,monkeypatch):
    r=own_wait;target,result=started_workorder(r);run_id=r.env.run_id;r.close()
    # The new opt-in policy must remain active in the new Runtime as in the
    # frozen candidate configuration, not merely in the old Python instance.
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(Path(__file__).resolve().parents[2]/'configs/industrial/controlled_teacher_diversity_v7_20261114.yaml'))
    restarted=Runtime(run_id)
    try:
        verified=dispatch(restarted,'verify_operation',operation_id=result['operation_id'])
        assert verified['business_observation']['_rev']==restarted.state()['business_versions'][target]
        assert restarted.wo.read(target)['status']=='INPRG'
        assert len(restarted.wo.read(target)['industrial_operations'])==3
    finally:
        restarted.close();r.close=lambda:None


def test_lost_workorder_reply_requires_explicit_verify_and_never_duplicate_create(own_wait,monkeypatch):
    from .test_recovery_repairs import request
    from industrial_agent.state.protocol import merge_expert
    r=own_wait;s=r.state();r.store.update_task('task',s['state_version'],event_id='create_permission',permissions=s['permissions']+['create_workorder'])
    r.meter.config['generation']['workorder_observation_policy']='acknowledged_document_v1'
    p=r.execute_tool('workorder','propose_workorder',{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'Lost reply regression'}})['proposal']
    merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01','summary':'Actual canonical create proposal.'},r.state()['state_version'],produced_proposal_hashes={p['hash']})
    request(r,p['id']);r.approve_pending()
    original=r.wo.apply
    def after_commit(*args,**kwargs):
        original(*args,**kwargs)
        raise TimeoutError('Synthetic response lost after actual commit')
    monkeypatch.setattr(r.wo,'apply',after_commit)
    result=r.execute_tool('workorder','execute_workorder',{'proposal_id':p['id']})
    assert result['status']=='unknown' and 'business_observation_evidence_id' not in result
    verified=dispatch(r,'verify_operation',operation_id=result['operation_id'])
    assert verified['status']=='succeeded'
    assert r.state()['business_versions'][result['target_id']]==verified['business_observation']['_rev']
    assert len(r.wo.read(result['target_id'])['industrial_operations'])==1
    assert r.store.connection.execute('SELECT attempt_count FROM outbox WHERE operation_id=?',(result['operation_id'],)).fetchone()[0]==1


def test_restart_reconciliation_publishes_actual_workorder_without_model_verification_credit(own_wait,monkeypatch):
    from .test_recovery_repairs import request
    from industrial_agent.state.protocol import merge_expert
    r=own_wait;s=r.state();r.store.update_task('task',s['state_version'],event_id='restart_create_permission',permissions=s['permissions']+['create_workorder'])
    p=r.execute_tool('workorder','propose_workorder',{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'Recovery observation regression'}})['proposal']
    merge_expert(r.store,'task','workorder',{'asset_id':'SIM_CHILLER_01','summary':'Actual canonical proposal.'},r.state()['state_version'],produced_proposal_hashes={p['hash']})
    request(r,p['id']);r.approve_pending()
    original=r.wo.apply
    def lose_reply(*args,**kwargs):
        original(*args,**kwargs);raise TimeoutError('Synthetic lost reply')
    monkeypatch.setattr(r.wo,'apply',lose_reply)
    unknown=r.execute_tool('workorder','execute_workorder',{'proposal_id':p['id']})
    assert unknown['status']=='unknown';run_id=r.env.run_id;r.close()
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(Path(__file__).resolve().parents[2]/'configs/industrial/controlled_teacher_diversity_v7_20261114.yaml'))
    restarted=Runtime(run_id)
    try:
        doc=restarted.wo.read(unknown['target_id'])
        assert restarted.state()['business_versions'][doc['_id']]==doc['_rev']
        assert restarted.store.operation(unknown['operation_id'])['status']=='succeeded'
        assert json.loads(restarted.store.operation(unknown['operation_id'])['verification_json'])['origin']=='automatic_reconcile'
        trace=list(map(json.loads,restarted.trace_path.read_text().splitlines()))
        assert not any(t['kind']=='coordinator_action' and t['action']['action']=='verify_operation' for t in trace)
        assert len(doc['industrial_operations'])==1
    finally:
        restarted.close();r.close=lambda:None


def test_workorder_observation_requires_exact_receipt_in_verified_document(own_wait):
    from industrial_agent.state.store import Conflict
    r=own_wait;target,result=started_workorder(r)
    doc=r.wo.read(target);doc['industrial_operations'][result['operation_id']]['payload_hash']='wrong'
    r.store.connection.execute('UPDATE business_views SET snapshot_json=? WHERE object_id=?',
        (json.dumps(doc),target))
    with pytest.raises(Conflict,match='does not match'):
        r.record_workorder_observation(result)


def test_applied_inspection_extra_wait_read_and_continue_same_grant(own_wait):
    r=own_wait;plan=inspect_then_wait(r);grant=r.state()['plan_approval'].copy()
    dispatch(r,'wait_external',ticks=3)
    r.execute_tool('workorder','sim_read_state',{})
    assert r.state()['plan_approval']==grant
    assert approval_options(r.state())[0]['status']=='already_approved'
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
    assert result['execution']=='submitted'
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==3


@pytest.mark.parametrize('when',['before_wait','after_wait'])
@pytest.mark.parametrize('change',['same_visible_fields','setpoint','equipment'])
def test_unexplained_revision_is_never_laundered_by_wait(own_wait,when,change):
    r=own_wait;plan=inspect_then_wait(r)
    if when=='after_wait':dispatch(r,'wait_external',ticks=2)
    doc=r.sim.read('SIM_CHILLER_01')
    if change=='same_visible_fields':doc['external_audit_marker']='external revision with unchanged public values'
    elif change=='setpoint':doc['parameters']['temperature_setpoint']=8.0
    else:doc['equipment']['controller']='EXTERNAL_CONTROLLER'
    # Actual external CAS, intentionally without announcing business_changed.
    r.sim.client.put('SIM_CHILLER_01',json=doc).raise_for_status()
    if when=='before_wait':dispatch(r,'wait_external',ticks=2)
    r.execute_tool('workorder','sim_read_state',{})
    assert r.state()['plan_approval']['revoked']
    with pytest.raises((ValueError,PermissionError)):
        r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==2


def test_pending_effect_wait_is_not_implicit_verification(own_wait):
    r=own_wait;plan=setup_plan(r,True)
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']});oid=result['operation_id']
    dispatch(r,'wait_external',ticks=4)
    r.execute_tool('monitoring','sim_read_state',{})
    assert not r.state()['plan_approval']['revoked']
    assert r.store.operation(oid)['status']=='submitted'
    assert r.state()['plan_progress']['index']==0
    dispatch(r,'verify_operation',operation_id=oid)
    assert r.state()['plan_progress']['index']==1
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==1


def test_wait_context_reports_observations_without_verifying_or_choosing_action(own_wait):
    r=own_wait;r.meter.config['generation']['control_transition_context_policy']='observed_wait_and_completion_v1'
    plan=setup_plan(r,True)
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']});oid=result['operation_id']
    dispatch(r,'wait_external',ticks=2)
    context=r.public_state()['control_wait_context']['operation_observation_history']
    assert context==[{'operation_id':oid,'cached_gateway_status':'submitted',
        'last_gateway_observation_at':r.store.operation(oid)['updated_at'],
        'wait_actions_since_last_gateway_observation':1,'ticks_waited_since_last_gateway_observation':2}]
    dispatch(r,'wait_external',ticks=3)
    context=r.public_state()['control_wait_context']['operation_observation_history'][0]
    assert context['wait_actions_since_last_gateway_observation']==2 and context['ticks_waited_since_last_gateway_observation']==5
    assert r.store.operation(oid)['status']=='submitted' and r.state()['plan_progress']['index']==0
    assert len(r.sim.read('SIM_CHILLER_01')['industrial_operations'])==1
    dispatch(r,'verify_operation',operation_id=oid)
    assert r.public_state()['control_wait_context']['operation_observation_history']==[]
    assert r.state()['plan_progress']['index']==1


def test_control_completion_context_never_fabricates_recovery_certificate(own_wait):
    r=own_wait;r.meter.config['generation']['control_transition_context_policy']='observed_wait_and_completion_v1'
    plan=setup_plan(r,True)
    for _ in range(4):
        result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
        dispatch(r,'wait_external',ticks=2);dispatch(r,'verify_operation',operation_id=result['operation_id'])
    dispatch(r,'wait_external',ticks=3)
    context=r.public_state()['repair_completion_context']
    assert context['control_steps_complete'] and context['recorded_completion_certificate_ids']==[]
    assert r.state()['completion_certificates']=={}
    observed=r.execute_tool('monitoring','verify_feedback',{})
    assert observed['effect']=='restored' and observed['certificate_id']
    assert r.public_state()['repair_completion_context']['recorded_completion_certificate_ids']==[observed['certificate_id']]


def test_wait_and_read_after_final_verification_keep_exact_four_step_history(own_wait):
    r=own_wait;plan=inspect_then_wait(r);grant=r.state()['plan_approval'].copy()
    for index in [2,3]:
        dispatch(r,'wait_external',ticks=2)
        result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
        dispatch(r,'wait_external',ticks=2)
        dispatch(r,'verify_operation',operation_id=result['operation_id'])
    dispatch(r,'wait_external',ticks=3)
    r.execute_tool('monitoring','sim_read_state',{})
    assert r.state()['plan_approval']==grant and r.state()['plan_progress']['index']==4
    assert len(set(r.state()['plan_progress']['operations']))==4


def test_wait_proof_survives_fresh_runtime_restart(own_wait):
    r=own_wait;plan=inspect_then_wait(r)
    dispatch(r,'wait_external',ticks=3);run_id=r.env.run_id;r.close()
    restarted=Runtime(run_id)
    try:
        restarted.execute_tool('workorder','sim_read_state',{})
        assert not restarted.state()['plan_approval']['revoked']
        result=restarted.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
        assert result['execution']=='submitted'
    finally:
        restarted.close()
        # The outer fixture owns cleanup; substitute a harmless closed runtime
        # close operation after the explicitly tested fresh-process boundary.
        r.close=lambda:None


@pytest.mark.parametrize('break_proof',['delete','wrong_hash'])
def test_missing_or_corrupt_transition_proof_blocks_adoption(own_wait,break_proof):
    r=own_wait;inspect_then_wait(r)
    dispatch(r,'wait_external',ticks=3)
    if break_proof=='delete':r.store.connection.execute('DELETE FROM owned_time_transitions')
    else:r.store.connection.execute("UPDATE owned_time_transitions SET before_hash='corrupt'")
    r.execute_tool('workorder','sim_read_state',{})
    assert r.state()['plan_approval']['revoked']


def test_external_change_after_scheduler_cas_does_not_enter_own_proof(own_wait,monkeypatch):
    r=own_wait;inspect_then_wait(r)
    original=r.sim.client.put
    def external_after_commit(*args,**kw):
        response=original(*args,**kw)
        if 'runtime_tick_' in str(kw.get('json',{}).get('applied_event_ids',[])):
            doc=r.sim.read('SIM_CHILLER_01');doc['external_audit_marker']='concurrent actor after CAS'
            original('SIM_CHILLER_01',json=doc).raise_for_status()
        return response
    monkeypatch.setattr(r.sim.client,'put',external_after_commit)
    dispatch(r,'wait_external',ticks=1)
    r.execute_tool('workorder','sim_read_state',{})
    assert r.state()['plan_approval']['revoked']


def test_replacement_archives_original_approval_and_actual_completed_operations(own_wait):
    r=own_wait;plan=inspect_then_wait(r)
    s=r.state();r.store.update_task('task',s['state_version'],event_id='explicit_revoke',plan_approval={**s['plan_approval'],'revoked':True})
    r.execute_tool('workorder','propose_control_plan',{'steps':[{'action':'sim_start','arguments':{}}]})
    row=r.store.connection.execute("SELECT record_json FROM control_plan_history WHERE kind='before_replacement'").fetchone()
    archived=json.loads(row[0])
    assert archived['plan']==plan and archived['approval']['revoked']
    assert archived['progress']['index']==2 and len(archived['operations'])==2
    assert all(op['status']=='succeeded' for op in archived['operations'])
    assert r.state()['plan_approval'] is None and r.state()['plan_progress'] is None


def test_statistics_evidence_uses_exact_observed_device_proof(own_wait):
    from .test_recovery_repairs import refresh,propose,request
    from industrial_agent.state.protocol import merge_expert
    r=own_wait;r.store.owned_control_progress=True
    stats=r.execute_tool('monitoring','numeric_quality_stats',{})
    merge_expert(r.store,'task','monitoring',{'asset_id':'SIM_CHILLER_01','summary':'Actual numeric observations.',
        'evidence_ids':[stats['evidence_id']]},r.state()['state_version'])
    refresh(r,'knowledge');plan=propose(r);request(r,'control_plan');r.approve_pending()
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
    dispatch(r,'wait_external',ticks=2);dispatch(r,'verify_operation',operation_id=result['operation_id'])
    dispatch(r,'wait_external',ticks=3)
    r.execute_tool('monitoring','numeric_quality_stats',{})
    assert not r.state()['plan_approval']['revoked']


def test_external_revision_followed_by_gateway_verification_cannot_be_laundered(own_wait):
    r=own_wait;plan=setup_plan(r,True)
    result=r.execute_tool('workorder','execute_control_plan',{'plan_hash':plan['hash']})
    dispatch(r,'wait_external',ticks=2)
    doc=r.sim.read('SIM_CHILLER_01');doc['external_audit_marker']='changed after own execution'
    r.sim.client.put('SIM_CHILLER_01',json=doc).raise_for_status()
    from industrial_agent.state.store import Conflict
    with pytest.raises(Conflict,match='unexplained'):
        dispatch(r,'verify_operation',operation_id=result['operation_id'])
    r.execute_tool('workorder','sim_read_state',{})
    assert r.state()['plan_approval']['revoked']
