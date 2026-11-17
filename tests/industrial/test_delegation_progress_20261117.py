"""New legal decision modes get bounded visits; prose and resume cannot reset them."""
import pytest

from industrial_agent.efficiency import LoopGuard, NoProgress
from industrial_agent.state.store import Store


def test_completed_execution_does_not_exhaust_next_proposal_and_oscillation_still_stops(tmp_path):
    path = tmp_path / 'state.sqlite'
    store = Store(path, ephemeral=True)
    state = store.create_task('task', 'SIM_CHILLER_01', [])
    guard = LoopGuard(store)
    device = {'status': 'STOPPED', 'inspection': 'synthetic setpoint response'}
    for _ in range(3):
        guard.before_model('expert:workorder', state, device, workorder_intent='execute_control_plan')
    with pytest.raises(NoProgress):
        guard.before_model('expert:workorder', state, device, workorder_intent='execute_control_plan')
    for _ in range(3):
        guard.before_model('expert:workorder', state, device, workorder_intent='read_or_propose')
    store.close()
    store = Store(path, ephemeral=True)
    guard = LoopGuard(store)
    for intent in ('execute_control_plan', 'read_or_propose'):
        with pytest.raises(NoProgress):
            guard.before_model('expert:workorder', state, device, workorder_intent=intent)
    store.close()


@pytest.mark.parametrize('scope,intent', [('coordinator', 'read_or_propose'),
    ('expert:knowledge', 'execute_control_plan'), ('expert:workorder', 'paraphrased new task'),
    ('expert:workorder', 'read_or_propose:new-id')])
def test_unbounded_or_unrelated_context_cannot_reset_progress(tmp_path, scope, intent):
    store = Store(tmp_path / 'state.sqlite', ephemeral=True)
    state = store.create_task('task', 'SIM_CHILLER_01', [])
    with pytest.raises(ValueError, match='canonical workorder intent'):
        LoopGuard(store).before_model(scope, state, {}, workorder_intent=intent)
    assert store.connection.execute('SELECT COUNT(*) FROM efficiency_visits').fetchone()[0] == 0
    store.close()


def test_runtime_uses_binding_intent_and_rephrasing_cannot_reset_guard():
    from industrial_agent.runtime import Runtime
    from tests.industrial.test_continuation import new_env

    env, store, sim = new_env()
    store.create_task('task', 'SIM_CHILLER_01', [])
    env._write(env.root / 'task_spec.json', {'kind': 'query', 'message': 'read only', 'permissions': []})
    store.close()
    sim.close()

    class ReachedGeneration(Exception):
        pass

    class LocalProbe:
        backend = 'scripted'
        max_tokens = 2048
        last_usage = None
        calls = 0

        def chat(self, *args, **kwargs):
            self.calls += 1
            raise ReachedGeneration()

    probe = LocalProbe()
    runtime = Runtime(env.run_id, providers={k: probe for k in ('coordinator', 'monitoring', 'knowledge', 'workorder')})
    binding = {'intent': 'read_or_propose', 'proposal_id': None, 'proposal_hash': None}
    try:
        for instruction in ('Read the receipt.', 'Propose the next step.', 'Different wording, same decision.'):
            with pytest.raises(ReachedGeneration):
                runtime.expert('workorder', instruction, workorder_binding=binding)
        with pytest.raises(NoProgress):
            runtime.expert('workorder', 'Yet another paraphrase.', workorder_binding=binding)
        assert probe.calls == 3
    finally:
        runtime.close()
