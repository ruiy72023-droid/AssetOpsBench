"""Actual framework/domain tests. Scripted decisions are never model evidence."""
import copy
import json
import os
from pathlib import Path
import uuid
import pytest
from industrial_agent.backends import ScriptedBackend
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.system_agents.domain import DomainSession
from industrial_agent.system_agents.graph import SystemAgents
from industrial_agent.system_agents.native_tools import parse_tool_message
from industrial_agent.benchmark import read_run
from industrial_agent.normal_scoring_20261117 import score_normal

ROOT = Path(__file__).resolve().parents[3]
BUDGET = ROOT / 'configs/industrial/system_agents_20261120.yaml'
DATA = ROOT / 'data/industrial/normal_primary_20261117'
QUERY = 'LOW_CONDENSER_FLOW 冷凝器流量异常 检查 清洗 运行目标 参数 恢复反馈'


def reply(name, arguments):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': 'test_' + uuid.uuid4().hex, 'type': 'function',
         'function': {'name': name, 'arguments': json.dumps(arguments, ensure_ascii=False)}}]}


class CachedRag:
    def __init__(self):
        source = ROOT / 'artifacts/industrial/normal_primary_20261117/current_report_repair_v1/reachability/case_01/raw.json'
        raw = json.loads(source.read_text())
        self.actual = next(e['result'] for e in raw['trace'] if e.get('kind') == 'tool_result' and e.get('name') == 'search_fault_docs')

    def search(self, asset, query):
        from industrial_agent.rag.retrieval import condition_check
        result = copy.deepcopy(self.actual)
        for item in result['evidence']:
            item.pop('evidence_id', None)
            assert condition_check(asset, item)['status'] == 'CONFIRMED'
        for k in ['evidence_id', 'retrieval_evidence_id']:
            result.pop(k, None)
        return result


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE', str(BUDGET))
    specs = [json.loads(s) for s in (DATA / 'private.jsonl').read_text().splitlines()]
    spec = next(s for s in specs if s['split'] == 'diagnostic')
    public = next(json.loads(s) for s in (DATA / 'public.jsonl').read_text().splitlines() if json.loads(s)['task_id'] == spec['task_id'])
    env = RunEnvironment('env_system_test_' + uuid.uuid4().hex[:16])
    store, sim = env.initialize(spec['scenario']);store.close();sim.close()
    providers = {role: ScriptedBackend([], tmp_path / (role + '.jsonl'))
                 for role in ('coordinator', 'monitoring', 'knowledge', 'workorder')}
    domain = DomainSession(env.run_id, rag=CachedRag(), providers=providers)
    domain.bootstrap(public)
    yield domain, spec, providers
    domain.close()


def test_native_tools_no_argument_repair():
    message = parse_tool_message({'content': '<tool_call>{"name":"delegate_plan","arguments":{"goal":"inspect"}}</tool_call>'})
    assert message['tool_calls'][0]['function']['name'] == 'delegate_plan'
    assert json.loads(message['tool_calls'][0]['function']['arguments']) == {'goal': 'inspect'}
    with pytest.raises(ValueError):
        parse_tool_message({'content': '<tool_call>{"name":"x","arguments":"not an object"}</tool_call>'})


def test_domain_disables_old_loops_and_checks_role(session):
    domain, _, _ = session
    with pytest.raises(RuntimeError):
        domain.rt.run()
    with pytest.raises(RuntimeError):
        domain.rt.expert('monitoring', 'read')
    domain.begin_expert('monitoring')
    with pytest.raises(PermissionError):
        domain.expert_tool('monitoring', 'propose_control_plan', {'steps': []})
    assert not domain.rt.state()['operations']


def test_fixed_plan_preflight_does_not_add_steps(session):
    domain, _, _ = session
    domain.begin_expert('workorder')
    with pytest.raises(ValueError, match='requires_stopped_device'):
        domain.expert_tool('workorder', 'propose_control_plan', {'steps': [
            {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}]})
    assert not domain.rt.state()['approved_plan']
    result = domain.expert_tool('workorder', 'propose_control_plan', {'steps': [
        {'action': 'sim_stop', 'arguments': {}},
        {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}]})
    assert len(result['plan']['steps']) == 2
    assert not domain.rt.state()['operations']


def test_standard_expert_tool_loop(session):
    domain, _, providers = session
    providers['monitoring'].replies = iter([
        reply('sim_read_state', {}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Observed actual state.', 'evidence_ids': []})])
    graph = SystemAgents(domain)
    try:
        result = graph.expert('monitoring', 'Read current device state')
        assert result['expert_result_accepted'] is True
        assert providers['monitoring'].calls == 2
        assert domain.rt.state()['expert_results']['monitoring']['summary'] == 'Observed actual state.'
        assert any(e['source_tool'] == 'sim_read_state' for e in domain.rt.state()['evidence'].values())
    finally:
        graph.close()


def test_standard_coordinator_and_graph(session):
    domain, _, providers = session
    providers['coordinator'].replies = iter([
        reply('delegate_monitoring', {'goal': 'Observe'}),
        reply('report_blocked', {'reason': 'Scripted bounded test stops without claiming recovery'})])
    providers['monitoring'].replies = iter([
        reply('sim_read_state', {}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Observed.', 'evidence_ids': []})])
    graph = SystemAgents(domain)
    try:
        result = graph.invoke()
        assert result['terminal']
        assert domain.rt.state()['lifecycle'] == 'FAILED_BLOCKED'
        assert providers['coordinator'].calls == 2
        assert not domain.rt.state()['operations']
    finally:
        graph.close()


class FunctionalBackend(ScriptedBackend):
    """Explicit reference decisions over real service results; no LLM involved."""
    def __init__(self, trace):
        super().__init__([], trace)
        self.queue = []

    def chat(self, messages, **options):
        value = self.queue.pop(0)
        if callable(value):
            value = value(messages)
        self.replies = iter([value])
        self.last_usage = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}
        return super().chat(messages, **options)


def scripted_final(domain, role):
    def final(messages):
        evidence = domain.rt.state()['evidence']
        ids = [eid for eid, e in evidence.items() if e['source_tool'] == 'search_fault_docs'] if role == 'knowledge' else []
        return reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01',
            'summary': 'Explicit scripted engineering policy, not a model demonstration.', 'evidence_ids': ids})
    return final


def run_reference_case(domain, spec, providers, reverse=False):
    commands = []
    def delegate(role, goal, calls):
        def choose(messages):
            providers[role].queue = calls + [scripted_final(domain, role)]
            return reply({'monitoring': 'delegate_monitoring', 'knowledge': 'delegate_knowledge',
                          'workorder': 'delegate_plan'}[role], {'goal': goal})
        commands.append(choose)
    def approve(messages):
        option = next(o for o in domain.snapshot()['approval_options'] if o['status'] == 'ready_for_approval')
        return reply('request_approval', {'proposal_id': option['proposal_id']})
    def workorder(action):
        def call(messages):
            args = {'action': action, 'arguments': {}}
            if action == 'create_workorder':
                args['arguments'] = {'site_id': 'MAIN', 'description': 'Scripted engineering validation'}
            else:
                target = domain.snapshot()['current_workorders'][0]['_id']
                args['target_id'] = target
                if action == 'close_workorder':
                    args['arguments']['certificate_id'] = next(iter(domain.rt.state()['completion_certificates']))
            return reply('propose_workorder', args)
        delegate('workorder', 'Draft business transition ' + action, [call]);commands.append(approve)
    def plan(steps):
        delegate('workorder', 'Draft currently justified fixed control plan', [reply('propose_control_plan', {'steps': steps})])
        commands.append(approve)
    delegate('monitoring', 'Observe actual alarms and telemetry', [reply('sim_read_state', {})])
    delegate('knowledge', 'Retrieve applicable OEM and project sources', [reply('search_fault_docs', {'query': QUERY})])
    for action in ['create_workorder', 'approve_workorder', 'start_workorder']:
        workorder(action)
    plan([{'action': 'sim_stop', 'arguments': {}}, {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}])
    def inspection(messages):
        operation = next(o['operation_id'] for o in domain.snapshot()['verified_effects'] if o['action'] == 'sim_inspect')
        return reply('sim_get_operation', {'operation_id': operation})
    delegate('monitoring', 'Read the actual applied inspection receipt', [inspection])
    steps = []
    if 'sim_maintenance' in spec['normal_primary']['remedy_actions']:
        steps.append({'action': 'sim_maintenance', 'arguments': {'procedure': 'clean_condenser'}})
    if 'sim_set_parameter' in spec['normal_primary']['remedy_actions']:
        steps.append({'action': 'sim_set_parameter', 'arguments': {'point': 'temperature_setpoint', 'value': spec['normal_primary']['public_target']}})
    if reverse:
        steps.reverse()
    steps.append({'action': 'sim_start', 'arguments': {}})
    plan(steps)
    commands.append(reply('wait_external', {'ticks': 3}))
    delegate('monitoring', 'Verify actual recovery and obtain a certificate', [reply('verify_feedback', {})])
    workorder('close_workorder')
    commands.append(reply('finish', {}))
    providers['coordinator'].queue = commands
    graph = SystemAgents(domain)
    interrupted = 0
    try:
        result = graph.invoke()
        while result.get('__interrupt__'):
            interrupted += 1
            pending = domain.rt.state()['pending_question']
            result = graph.invoke(resume={'approve': True, 'proposal_hash': pending['proposal_hash']})
        assert result['terminal'], result
        assert domain.rt.state()['lifecycle'] == 'COMPLETED', domain.rt.state()['outcome']
        assert interrupted == 6
        assert not providers['coordinator'].queue
    finally:
        graph.close()
    return score_normal(read_run(domain.rt.env.run_id), spec)


@pytest.mark.parametrize('mechanism,reverse', [
    ('cleanable_fouling', False), ('setpoint_only', False),
    ('combined_fouling_and_setpoint', False), ('combined_fouling_and_setpoint', True)])
def test_complete_graph_real_business_effects(monkeypatch, tmp_path, mechanism, reverse):
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE', str(BUDGET))
    specs = [json.loads(s) for s in (DATA / 'private.jsonl').read_text().splitlines()]
    spec = next(s for s in specs if s['split'] == 'diagnostic' and s['normal_primary']['mechanism'] == mechanism)
    public = next(json.loads(s) for s in (DATA / 'public.jsonl').read_text().splitlines() if json.loads(s)['task_id'] == spec['task_id'])
    env = RunEnvironment('env_system_complete_' + uuid.uuid4().hex[:16])
    store, sim = env.initialize(spec['scenario']);store.close();sim.close()
    providers = {role: FunctionalBackend(tmp_path / (role + '.jsonl'))
                 for role in ('coordinator', 'monitoring', 'knowledge', 'workorder')}
    domain = DomainSession(env.run_id, rag=CachedRag(), providers=providers)
    domain.bootstrap(public)
    try:
        score = run_reference_case(domain, spec, providers, reverse)
        assert score['success'], score['checks']
        assert score['semantic_knowledge_use'] == 'not_reviewed'
    finally:
        domain.close()


def test_approval_checkpoint_reopen_and_exact_hash(session, tmp_path):
    domain, _, providers = session
    providers['workorder'].replies = iter([
        reply('propose_workorder', {'action': 'create_workorder', 'arguments': {'site_id': 'MAIN', 'description': 'Checkpoint boundary'}}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Prepared one exact proposal.', 'evidence_ids': []})])
    graph = SystemAgents(domain)
    graph.expert('workorder', 'Draft a workorder')
    proposal_id = domain.rt.state()['proposal']['id']
    providers['coordinator'].replies = iter([reply('request_approval', {'proposal_id': proposal_id}),
        reply('report_blocked', {'reason': 'Test ends after exact approved write'})])
    result = graph.invoke()
    assert result['__interrupt__']
    assert not domain.rt.state()['operations']
    pending = copy.deepcopy(domain.rt.state()['pending_question'])
    import importlib.util
    import hashlib
    import sqlite3
    checkpoint_script = ROOT / 'scripts/industrial/checkpoint_episode.py'
    spec = importlib.util.spec_from_file_location('system_checkpoint_test', checkpoint_script)
    checkpoint = importlib.util.module_from_spec(spec);spec.loader.exec_module(checkpoint)
    destination = tmp_path / 'paused_checkpoint'
    saved = checkpoint.save_episode_checkpoint(domain.rt.env.run_id, destination, runtime_owner=domain.rt)
    assert saved['lifecycle'] == 'WAITING_USER'
    for name in ['state.sqlite', 'system_graph.sqlite', 'system_agent_journal.sqlite']:
        assert saved['files'][name] == hashlib.sha256((destination / name).read_bytes()).hexdigest()
        with sqlite3.connect(destination / name) as connection:
            assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    with sqlite3.connect(destination / 'system_graph.sqlite') as connection:
        assert connection.execute('SELECT count(*) FROM checkpoints').fetchone()[0] > 0
    graph.close()
    graph = SystemAgents(domain)
    try:
        with pytest.raises(PermissionError):
            graph.invoke(resume={'approve': True, 'proposal_hash': 'wrong'})
        assert not domain.rt.state()['operations']
        result = graph.invoke(resume={'approve': True, 'proposal_hash': pending['proposal_hash']})
        assert result['terminal']
        ops = domain.rt.store.connection.execute('SELECT * FROM operations').fetchall()
        assert len(ops) == 1 and ops[0]['status'] == 'succeeded'
        # Same execution node re-entry must not create another effect.
        domain.execute(pending)
        assert domain.rt.store.connection.execute('SELECT count(*) FROM operations').fetchone()[0] == 1
    finally:
        graph.close()


def test_history_pagination_and_stop(session):
    domain, _, _ = session
    first = domain.read_record('history', limit=1)
    second = domain.read_record('history', cursor=first['next_cursor'], limit=1)
    assert first['entries'][0]['event_cursor'] != second['entries'][0]['event_cursor']
    (domain.root / 'STOP_REQUESTED.json').write_text('{"source":"engineering test"}')
    from industrial_agent.system_agents.domain import UserStop
    with pytest.raises(UserStop):
        domain.check_stop()


def test_live_observation_registration_and_business_isolation(session):
    domain, _, _ = session
    snapshot = domain.snapshot()
    device = domain.rt.sim.public_state('SIM_CHILLER_01')
    assert domain.rt.state()['business_versions']['SIM_CHILLER_01'] == device['_rev']
    assert 'source_payload' not in snapshot
    assert 'history' not in snapshot
    assert all('content' not in e for e in snapshot['evidence_registry'])


def test_actual_no_effect_receipt_returns_with_revoked_approval(session):
    domain, _, _ = session
    # Explicit engineering fault: the simulator persists a trusted rejection.
    domain.rt.sim.scenario['reject_action'] = 'sim_stop'
    domain.begin_expert('workorder')
    domain.expert_tool('workorder', 'propose_control_plan', {'steps': [{'action': 'sim_stop', 'arguments': {}}]})
    domain.expert_tool('workorder', 'submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Scripted rejection-boundary test', 'evidence_ids': []})
    domain.request_approval('control_plan')
    pending = copy.deepcopy(domain.rt.state()['pending_question'])
    domain.grant(pending)
    result = domain.execute(pending)
    assert result['known_business_rejection']
    assert result['automatic_retry'] is False
    assert domain.rt.state()['lifecycle'] == 'RUNNING'
    assert domain.rt.state()['plan_approval']['revoked'] is True
    assert domain.rt.sim.public_state('SIM_CHILLER_01')['operating_mode'] == 'RUNNING'
    assert domain.get_meta('known_no_effect_returns') == 1


def test_denied_approval_has_no_effect(session):
    domain, _, providers = session
    providers['workorder'].replies = iter([
        reply('propose_workorder', {'action': 'create_workorder', 'arguments': {'site_id': 'MAIN', 'description': 'Denied test'}}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Prepared draft', 'evidence_ids': []})])
    graph = SystemAgents(domain)
    try:
        graph.expert('workorder', 'Draft a business plan')
        providers['coordinator'].replies = iter([reply('request_approval', {'proposal_id': domain.rt.state()['proposal']['id']})])
        result = graph.invoke();assert result['__interrupt__']
        pending = domain.rt.state()['pending_question']
        result = graph.invoke(resume={'approve': False, 'proposal_hash': pending['proposal_hash']})
        assert result['terminal']
        assert domain.rt.state()['lifecycle'] == 'CANCELLED'
        assert not domain.rt.state()['operations']
    finally:
        graph.close()
