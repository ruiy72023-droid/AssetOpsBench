"""Real persisted feedback and certificate boundaries; no model/API calls."""
import copy
import json

import pytest

from industrial_agent.environment.simulator import CouchSimulator, feedback_window_complete, verify_recovery
from industrial_agent.environment.telemetry_profiles_20261114 import VERSION, extend_public_contract, validate
from industrial_agent.evaluation import CompletionVerifier
from .test_simulator import command, setup


def profile(kind, recover=None):
    return {'version': VERSION, 'kind': kind, 'recover_at_tick': recover}


@pytest.mark.parametrize('bad', [None, {}, profile('unknown'), profile([]), profile('missing', True),
    profile('missing', 0), profile('stale', 1.5), profile('invalid', 10001),
    {**profile('invalid'), 'extra': True}])
def test_invalid_configuration_fails_closed(bad):
    with pytest.raises(ValueError):
        validate(bad)


@pytest.mark.parametrize('kind', ['invalid', 'missing', 'stale'])
@pytest.mark.parametrize('responds', [True, False])
def test_unavailable_sensor_cannot_prove_recovery_or_nonrecovery(tmp_path, kind, responds):
    store, sim, gateway, _, run_id, private = setup(tmp_path, responds=responds)
    try:
        sim.scenario['telemetry_profile'] = profile(kind, recover=4)
        private.write_text(json.dumps(sim.scenario))
        for action, args in [('sim_stop', {}), ('sim_maintenance', {'procedure': 'clean_condenser'}), ('sim_start', {})]:
            assert command(store, sim, gateway, action, args)[1]['status'] == 'succeeded'
        for tick in range(1, 4):
            sim.advance('SIM_CHILLER_01', ticks=1, event_id=f'tick_{tick}')
        state = sim.public_state('SIM_CHILLER_01')
        assert all(o['quality'] == kind for o in state['observations'][-3:])
        if kind in {'missing', 'stale'}:
            assert all(o['flow'] is None for o in state['observations'][-3:])
        if kind == 'stale':
            assert {o['timestamp'] for o in state['observations'][-3:]} == {0}
        assert not feedback_window_complete(state)
        assert not verify_recovery(state)
        with pytest.raises(ValueError, match='feedback window'):
            CompletionVerifier(store, sim).issue('task')
        assert all(sim.public_state('SIM_CHILLER_01') == state for _ in range(4))
        assert 'telemetry_profile' not in json.dumps(state)
        assert 'recover_at_tick' not in json.dumps(state)
        # Resume real storage; do not clear faults by reopening or re-reading.
        sim.close()
        sim = CouchSimulator(run_id, private)
        gateway.adapter = sim
        assert sim.public_state('SIM_CHILLER_01') == state
        for tick in range(4, 7):
            sim.advance('SIM_CHILLER_01', ticks=1, event_id=f'tick_{tick}')
            if tick < 6:
                assert not feedback_window_complete(sim.public_state('SIM_CHILLER_01'))
        state = sim.public_state('SIM_CHILLER_01')
        assert feedback_window_complete(state)
        assert verify_recovery(state) is responds
        verifier = CompletionVerifier(store, sim)
        if responds:
            cid = verifier.issue('task')
            assert verifier.validate(cid, 'SIM_CHILLER_01')['feedback_ids'] == [o['id'] for o in state['observations'][-3:]]
        else:
            with pytest.raises(ValueError, match='feedback window'):
                verifier.issue('task')
        records = sim.read('SIM_CHILLER_01')['industrial_operations']
        assert len(records) == 3  # Sensor waiting must not repeat repairs.
    finally:
        gateway.close(); sim.close(); store.close()


def test_permanent_missing_and_optional_contract_composition(tmp_path):
    from industrial_agent.environment.contract import SIMULATION_CONTRACT
    from industrial_agent.environment.recovery_profiles_20261113 import extend_public_contract as recovery_contract
    original = copy.deepcopy(SIMULATION_CONTRACT)
    for base in (original, recovery_contract(original)):
        result = extend_public_contract(base)
        assert result['feedback_verification'] == original['feedback_verification']
        assert 'recover_at_tick' not in json.dumps(result)
        assert 'kind' not in result['telemetry_extension']
    assert SIMULATION_CONTRACT == original
    store, sim, gateway, _, _, _ = setup(tmp_path)
    try:
        sim.scenario['telemetry_profile'] = profile('missing')
        sim.advance('SIM_CHILLER_01', ticks=100, event_id='late')
        assert sim.public_state('SIM_CHILLER_01')['observations'][-1]['flow'] is None
        assert not feedback_window_complete(sim.public_state('SIM_CHILLER_01'))
    finally:
        gateway.close(); sim.close(); store.close()


@pytest.mark.parametrize('kind', ['invalid', 'missing', 'stale'])
def test_actual_expert_tools_publish_insufficient_evidence_and_contract(kind):
    import uuid
    from industrial_agent.environment.run import RunEnvironment
    from industrial_agent.runtime import Runtime
    env = RunEnvironment('env_telemetry_' + uuid.uuid4().hex[:12])
    store, sim = env.initialize({'scenario_version': 'scenario_v1', 'model_version': 'rule_chiller_v1',
        'seed': 17, 'responds_to_cleaning': True, 'inspection_finding': 'synthetic fouling',
        'delay_ticks': 0, 'telemetry_profile': profile(kind)})
    store.create_task('task', 'SIM_CHILLER_01', [])
    env._write(env.root / 'task_spec.json', {'kind': 'query', 'message': 'observe only', 'permissions': []})
    store.close(); sim.close()
    runtime = Runtime(env.run_id)
    try:
        runtime.sim.advance('SIM_CHILLER_01', ticks=1, event_id='fault')
        result = runtime.execute_tool('monitoring', 'verify_feedback', {})
        assert result['effect'] == 'insufficient_evidence'
        assert result['certificate_id'] is None
        result = runtime.execute_tool('monitoring', 'numeric_quality_stats', {})
        assert result['valid_samples'] == 0
        assert result['samples'] == 2
        assert result['latest_flow'] is None
        assert result['minimum'] is None and result['maximum'] is None
        assert result['latest_observation_quality'] == kind
        assert not result['latest_flow_is_historical']
        # A previously valid value must be marked historical during a later outage.
        runtime.sim.scenario.pop('telemetry_profile')
        runtime.sim.advance('SIM_CHILLER_01', ticks=1, event_id='available')
        runtime.sim.scenario['telemetry_profile'] = profile(kind)
        runtime.sim.advance('SIM_CHILLER_01', ticks=1, event_id='outage_again')
        result = runtime.execute_tool('monitoring', 'numeric_quality_stats', {})
        assert result['valid_samples'] == 1
        assert result['latest_flow_is_historical']
        assert result['latest_observation_quality'] == kind
        contract = runtime.public_state()['project_simulation_contract']
        assert contract['telemetry_extension']['version'] == VERSION
        assert 'recover_at_tick' not in json.dumps(runtime.public_state())
    finally:
        runtime.close()
