"""Regress the real normal expert path, retaining current gates and report sources."""
import copy
import json
import sqlite3
from types import SimpleNamespace

import pytest

from industrial_agent.current_report_view_20261117 import restore
from industrial_agent.expert_context import restore_messages, expert_view
from industrial_agent.normal_prompt_20261117 import NormalRuntime
from industrial_agent.state.store import digest
from tests.industrial.test_continuation import new_env
from tests.industrial.test_expert_context import FakeRag, tool_reply


def runtime_stub(view, variant='chinese'):
    db = sqlite3.connect(':memory:')
    db.execute('create table task_events(seq integer,state_version integer,payload_json text,task_id text)')
    raw = {k: v for k, v in view['expert_results']['workorder'].items() if k != 'full_result_ref'}
    for version in (2, 4):
        db.execute('insert into task_events values(?,?,?,?)', (version, version,
            json.dumps({'snapshot': {'expert_results': {'workorder': raw}}}), 'task'))
    rt = object.__new__(NormalRuntime)
    rt.prompt_variant = variant
    rt.store = SimpleNamespace(connection=db)
    rt.spec = {'kind': 'maintenance'}
    rt.public_state = lambda: copy.deepcopy(view)
    return rt, db


@pytest.mark.parametrize('status,revoked', [('already_approved', False),
    ('ready_for_approval', False), ('stale', True)])
@pytest.mark.parametrize('role', ['knowledge', 'monitoring', 'workorder'])
def test_expert_uses_current_approval_not_older_waiting_summary(role, status, revoked):
    raw = {'asset_id': 'SIM_CHILLER_01', 'summary': '待协调者精确批准后另行执行',
           'gaps': ['尚无适用知识'], 'evidence_ids': ['e_original']}
    view = {'task_id': 'task', 'state_version': 9, 'approval_options': [{'status': status}],
            'plan_approval': {'hash': 'exact', 'revoked': revoked}, 'evidence': {},
            'expert_results': {'workorder': {**raw, 'full_result_ref': {'result_hash': digest(raw)}}}}
    rt, db = runtime_stub(view)
    try:
        payload = rt.expert_context(role, '核对当前方案', navigation=True)
        assert payload['state']['plan_approval'] == view['plan_approval']
        assert payload['state']['approval_options'] == view['approval_options']
        assert 'summary' not in payload['state']['expert_results']['workorder']
        old = payload['historical_expert_reports']['workorder']
        assert old['summary'] == raw['summary'] and old['recorded_at_state_version'] == 2
        partitioned = dict(payload, current_state=payload['state'])
        assert restore(partitioned) == expert_view(view, role)
        assert 'historical_expert_reports' in rt.expert_context_guidance()
    finally:
        db.close()


def test_original_variant_retains_original_expert_interface():
    view = {'task_id': 'task', 'expert_results': {'workorder': {'summary': '旧报告'}}, 'evidence': {}}
    rt, db = runtime_stub(view, 'original')
    try:
        payload = rt.expert_context('workorder', '检查', navigation=True)
        assert payload['state'] == expert_view(view, 'workorder')
        assert 'historical_expert_reports' not in payload and rt.expert_context_guidance() == ''
    finally:
        db.close()


def test_actual_expert_loop_refreshes_partition_and_preserves_raw_context():
    env, store, sim = new_env()
    store.create_task('task', 'SIM_CHILLER_01', [])
    raw = {'asset_id': 'SIM_CHILLER_01', 'summary': '旧摘要：等待批准', 'gaps': [], 'evidence_ids': []}
    current = store.load_task('task')
    store.update_task('task', current['state_version'], event_id='old-report',
                      event_kind='saved-report', expert_results={'workorder': raw})
    env._write(env.root / 'task_spec.json', {'kind': 'query', 'message': 'read', 'permissions': []})
    store.close()
    sim.close()
    captured = []

    class Backend:
        backend = 'scripted'
        model = 'SCRIPTED_TEST_ONLY'
        max_tokens = 2048
        calls = 0

        def chat(self, messages, **options):
            self.calls += 1
            decoded = restore_messages(messages)
            context = json.loads(decoded[1]['content'])
            captured.append(context)
            assert 'Live records are in state' in decoded[0]['content']
            assert 'summary' not in context['state']['expert_results']['workorder']
            assert context['historical_expert_reports']['workorder']['summary'] == raw['summary']
            if self.calls == 1:
                return tool_reply('sim_read_state', {}, 'observe'), {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}
            return tool_reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01',
                'summary': '实际读取已完成', 'evidence_ids': []}, 'done'), {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}

    backend = Backend()
    rt = NormalRuntime(env.run_id, providers={r: backend for r in
        ('coordinator', 'monitoring', 'knowledge', 'workorder')}, rag=FakeRag())
    rt.prompt_variant = 'chinese'
    try:
        assert rt.expert('monitoring', '只读取真实状态')['summary'] == '实际读取已完成'
        assert len(captured) == 2 and captured[1]['state']['state_version'] > captured[0]['state']['state_version']
        saved = json.loads(next((env.root / 'expert_contexts').glob('*.json')).read_text())
        initial = json.loads(saved['raw_messages'][1]['content'])
        assert initial['historical_expert_reports']['workorder']['summary'] == raw['summary']
        assert rt.state()['budget']['api_calls'] == 0
    finally:
        rt.close()
