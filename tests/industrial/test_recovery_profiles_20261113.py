"""Causal, approval-backed regression checks for the opt-in simulator extension."""
import copy
import json

import pytest

from industrial_agent.environment.recovery_profiles_20261113 import PROFILES, flow_for, validate
from industrial_agent.environment.simulator import verify_recovery
from industrial_agent.evaluation import CompletionVerifier
from .test_simulator import setup, command


def profile(kind):
    p={'version':'synthetic_recovery_profiles_v1','kind':kind}
    if kind in {'setpoint_only','combined_fouling_and_setpoint'}:p['target_setpoint']=11.
    return p


def doc(cleaned=False,setpoint=7.,mode='RUNNING'):
    return {'industrial_operations':{'m':{'action':'sim_maintenance','execution_status':'applied' if cleaned else 'rejected'}},
            'parameters':{'temperature_setpoint':setpoint},'operating_mode':mode}


@pytest.mark.parametrize('kind,expected',[
    ('cleanable_fouling',[20,100,20,100]),('setpoint_only',[20,20,100,100]),
    ('combined_fouling_and_setpoint',[20,55,55,100]),('persistent_obstruction',[20,20,20,20]),
    ('persistent_low_supply',[35,35,35,35]),('partial_cleaning',[20,65,20,65])])
def test_distinct_causal_responses(kind,expected):
    assert [flow_for(profile(kind),doc(c,v)) for c,v in [(False,7),(True,7),(False,11),(True,11)]]==expected
    assert flow_for(profile(kind),doc(True,11,'STOPPED'))==0
    assert flow_for(profile(kind),doc(False,10.5))==expected[0]


@pytest.mark.parametrize('invalid',[None,{}, {'version':'synthetic_recovery_profiles_v1','kind':'unknown'},
    {**profile('setpoint_only'),'target_setpoint':True},{**profile('setpoint_only'),'target_setpoint':float('nan')},
    {**profile('setpoint_only'),'target_setpoint':16},{**profile('setpoint_only'),'unexpected':1},
    {**profile('cleanable_fouling'),'target_setpoint':11}])
def test_invalid_or_ambiguous_profile_rejected(invalid):
    with pytest.raises(ValueError):validate(invalid)


@pytest.mark.parametrize('kind',sorted(PROFILES))
def test_real_receipts_feedback_certificate_and_hidden_profile(tmp_path,kind):
    store,sim,g,_,_,private=setup(tmp_path)
    try:
        sim.scenario['recovery_profile']=profile(kind)
        private.write_text(json.dumps(sim.scenario))
        for action,args in [('sim_stop',{}),('sim_inspect',{'inspection':'condenser'})]:
            assert command(store,sim,g,action,args)[1]['status']=='succeeded'
        if kind!='setpoint_only':
            assert command(store,sim,g,'sim_maintenance',{'procedure':'clean_condenser'})[1]['status']=='succeeded'
        if kind in {'setpoint_only','combined_fouling_and_setpoint'}:
            assert command(store,sim,g,'sim_set_parameter',{'point':'temperature_setpoint','value':11.})[1]['status']=='succeeded'
        assert command(store,sim,g,'sim_start')[1]['status']=='succeeded'
        verifier=CompletionVerifier(store,sim)
        with pytest.raises(ValueError,match='feedback window'):verifier.issue('task')
        for i in range(3):sim.advance('SIM_CHILLER_01',ticks=1,event_id=f'feedback_{i}')
        visible=sim.public_state('SIM_CHILLER_01')
        assert not {'recovery_profile','target_setpoint','pending_events','industrial_operations'}&visible.keys()
        assert 'synthetic_recovery_profiles_v1' not in json.dumps(visible)
        success=kind in {'cleanable_fouling','setpoint_only','combined_fouling_and_setpoint'}
        assert verify_recovery(visible)==success
        if success:
            cid=verifier.issue('task');cert=verifier.validate(cid,'SIM_CHILLER_01')
            assert cert['verifier']=='persistent_feedback_recovery_profiles_v1'
            assert len(cert['operation_ids'])==(4 if kind!='combined_fouling_and_setpoint' else 5)
            sim.advance('SIM_CHILLER_01',ticks=1,event_id='changed_after_certificate')
            with pytest.raises(ValueError,match='feedback changed'):verifier.validate(cid,'SIM_CHILLER_01')
        else:
            with pytest.raises(ValueError,match='feedback window'):verifier.issue('task')
    finally:g.close();sim.close();store.close()


def test_legacy_certificate_is_unchanged_and_requires_maintenance(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        for action,args in [('sim_stop',{}),('sim_maintenance',{'procedure':'clean_condenser'}),('sim_start',{})]:
            command(store,sim,g,action,args)
        for i in range(3):sim.advance('SIM_CHILLER_01',ticks=1,event_id=f'legacy_{i}')
        verifier=CompletionVerifier(store,sim);cid=verifier.issue('task');cert=verifier.validate(cid,'SIM_CHILLER_01')
        assert cert['verifier']=='persistent_feedback_v1'
        assert not {'recovery_contract_version','required_remedy_actions'}&cert.keys()
        snapshot=copy.deepcopy(sim.read('SIM_CHILLER_01'))
        snapshot['industrial_operations']={k:r for k,r in snapshot['industrial_operations'].items() if r['action']!='sim_maintenance'}
        original_read=sim.read
        sim.read=lambda asset:snapshot
        with pytest.raises(ValueError):verifier.issue('task')
        sim.read=original_read
    finally:g.close();sim.close();store.close()


@pytest.mark.parametrize('finding,code',[
    ('synthetic low upstream supply','SYN_LOW_UPSTREAM_SUPPLY'),
    ('synthetic partial fouling','SYN_PARTIAL_FOULING'),('synthetic setpoint response',None)])
def test_new_inspection_claims_need_exact_actual_receipt(tmp_path,finding,code):
    from industrial_agent.state.protocol import record_evidence, merge_expert
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        sim.scenario['inspection_finding']=finding
        command(store,sim,g,'sim_stop')
        op,result=command(store,sim,g,'sim_inspect',{'inspection':'condenser'})
        receipt=sim.get_operation('SIM_CHILLER_01',op['operation_id'])
        actual=receipt['inspection_result'];assert actual['finding_code']==code
        if code is None:
            assert actual['verified_claim'] is None
            assert actual['observed_temperature_setpoint']==7.
            return
        evidence=record_evidence(store,'task','sim_get_operation',op['operation_id'],str(receipt['after_version']),receipt)
        hypothesis={'id':'cause','claim':actual['verified_claim'],'verification_code':code,'support_ids':[evidence['id']],'status':'verified_synthetic'}
        result={'asset_id':'SIM_CHILLER_01','summary':'Actual project inspection receipt.','evidence_ids':[evidence['id']],'hypotheses':[hypothesis]}
        merge_expert(store,'task','monitoring',result,store.load_task('task')['state_version'])
        result['hypotheses'][0]['claim']='Invented stronger root-cause claim'
        with pytest.raises(ValueError,match='actual applied sim_inspect'):
            merge_expert(store,'task','monitoring',result,store.load_task('task')['state_version'])
    finally:g.close();sim.close();store.close()


def test_extended_contract_has_no_conflicting_legacy_completion_rule():
    from industrial_agent.environment.contract import SIMULATION_CONTRACT
    from industrial_agent.environment.recovery_profiles_20261113 import extend_public_contract
    before=copy.deepcopy(SIMULATION_CONTRACT)
    c=extend_public_contract(SIMULATION_CONTRACT)
    assert c['version']=='rule_chiller_v1_public_contract_recovery_profiles_1'
    assert 'remedy/start' in c['close_requires'] and 'maintenance/start' not in c['close_requires']
    assert 'INPRG and exact user approval' in c['close_requires']
    assert 'parameter-change/start' in c['recovery_extension']['completion_evidence']
    assert SIMULATION_CONTRACT==before
    c['actions']['sim_start']['mutated']=True
    assert SIMULATION_CONTRACT==before
    assert not {'kind','target_setpoint','recovery_profile'}&c.keys()
