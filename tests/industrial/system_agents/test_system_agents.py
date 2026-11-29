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


def verify_workorder_only(domain, graph, transition):
    from unittest.mock import patch
    from industrial_agent.system_agents.contracts import ToolContractError

    tool_names = {tool.name for tool in graph._coordinator_tools()}
    assert 'delegate_workorder_transition' in tool_names and 'delegate_plan' not in tool_names
    rejected = graph._perform_action({'decision': {'action': 'delegate_plan', 'arguments': {'goal': 'Device plan'}}})
    assert rejected['rejected'] and rejected['feedback']['error_code'] == 'DEVICE_PLAN_UNAVAILABLE'
    state = domain.rt.state()
    device = domain.rt.sim.public_state(state['asset_id'])
    changed = {**device, '_rev': 'fixture-external-change',
               'parameters': {**device['parameters'], 'temperature_setpoint': 15}}
    with patch.object(domain.rt.sim, 'public_state', return_value=changed):
        assert 'delegate_plan' in {tool.name for tool in graph._coordinator_tools()}
        with pytest.raises(ToolContractError) as error:
            domain.workorder_transition(transition['workorder_id'], expected=transition)
        assert error.value.details['current_transition']['missing_prerequisites'] == ['valid_recovery_certificate']


def run_reference_case(domain, spec, providers, reverse=False, collect=False, inspection_first=False):
    commands = []
    def delegate(role, goal, calls, *, workorder_transition=False):
        def choose(messages):
            providers[role].queue = calls + [scripted_final(domain, role)]
            if workorder_transition:
                transition = domain.snapshot()['workorder_transitions'][0]
                assert not transition['missing_prerequisites']
                target = transition['workorder_id']
                assert bool(transition['receipt_refs']) == bool(target)
                if spec['task_id'] == 'normal_dev_02' and transition['transition'] == 'close_workorder':
                    verify_workorder_only(domain, graph, transition)
                return reply('delegate_workorder_transition', {'workorder_id': target} if target else {})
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
                    args['arguments']['certificate_id'] = next(iter(domain.snapshot()['certificates']))
            return reply('propose_workorder', args)
        delegate('workorder', 'Draft business transition ' + action, [call],
                 workorder_transition=True)
        commands.append(approve)
    def plan(steps):
        delegate('workorder', 'Draft currently justified fixed control plan', [reply('propose_control_plan', {'steps': steps})])
        commands.append(approve)
    delegate('monitoring', 'Observe actual alarms and telemetry', [reply('sim_read_state', {})])
    if not inspection_first:
        delegate('knowledge', 'Retrieve applicable OEM and project sources', [reply('search_fault_docs', {'query': QUERY})])
    workorder('create_workorder')
    if not collect:
        workorder('approve_workorder')
        workorder('start_workorder')
    plan([{'action': 'sim_stop', 'arguments': {}}, {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}])
    def inspection(messages):
        operation = next(o['operation_id'] for o in domain.snapshot()['verified_effects'] if o['action'] == 'sim_inspect')
        return reply('sim_get_operation', {'operation_id': operation})
    delegate('monitoring', 'Read the actual applied inspection receipt', [inspection])
    if inspection_first:
        delegate('knowledge', 'Retrieve applicable OEM and project sources after actual inspection', [reply('search_fault_docs', {'query': QUERY})])
    steps = []
    if 'sim_maintenance' in spec['normal_primary']['remedy_actions']:
        steps.append({'action': 'sim_maintenance', 'arguments': {'procedure': 'clean_condenser'}})
    if 'sim_set_parameter' in spec['normal_primary']['remedy_actions']:
        steps.append({'action': 'sim_set_parameter', 'arguments': {'point': 'temperature_setpoint', 'value': spec['normal_primary']['public_target']}})
    if reverse:
        steps.reverse()
    steps.append({'action': 'sim_start', 'arguments': {}})
    plan(steps)
    if collect:
        commands.append(reply('collect_recovery_window', {'max_ticks': 3}))
        workorder('approve_workorder')
        workorder('start_workorder')
    else:
        commands.append(reply('wait_external', {'ticks': 3}))
        delegate('monitoring', 'Verify actual recovery and obtain a certificate', [reply('verify_feedback', {})])
    workorder('close_workorder')
    if spec['task_id'] == 'normal_dev_01':
        from unittest.mock import patch
        from industrial_agent.state.store import Conflict

        execute = domain.execute

        def check_close(pending):
            result = execute(pending)
            if result.get('target_type') != 'workorder' or json.loads(result['payload_json'])['action'] != 'close_workorder':
                return result
            task = domain.rt.state()
            missing, proof = domain.rt.maintenance_completion(task)
            assert not missing and proof
            wrong_target = {**task, 'goal': 'temperature_setpoint=100'}
            missing, proof = domain.rt.maintenance_completion(wrong_target)
            assert proof is None and missing[0]['condition'] == 'public_temperature_target'
            original_device = domain.rt.sim.public_state(task['asset_id'])
            with patch.object(domain.rt.sim, 'public_state', return_value={**original_device, '_rev': 'changed'}):
                missing, proof = domain.rt.maintenance_completion(task)
                assert proof is None and any(g['condition'] == 'valid_recovery_certificate' for g in missing)
            doc = domain.rt.wo.read(result['target_id'])
            with patch.object(domain.rt.wo, 'read', return_value={**doc, 'completion_evidence': {}}):
                with pytest.raises(Conflict, match='disagrees with the close certificate'):
                    domain.rt.maintenance_completion(task)
            return result

        domain.execute = check_close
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
        completion = domain.rt.state()['outcome']['maintenance_completion']
        assert completion['source'] == 'verified_automatic'
        assert completion['action'] == 'close_workorder'
        assert domain.rt.store.operation(completion['operation_id'])['status'] == 'succeeded'
        assert domain.rt.wo.read(completion['workorder_id'])['status'] == 'COMP'
        assert graph.invoke()['terminal']
        events = domain.rt.store.connection.execute(
            "SELECT COUNT(*) FROM task_events WHERE event_kind='maintenance_finished'").fetchone()
        assert events[0] == 1
        assert not providers['coordinator'].queue
    finally:
        graph.close()
    return score_normal(read_run(domain.rt.env.run_id), spec)


@pytest.mark.parametrize('mechanism,reverse,collect,inspection_first', [
    ('cleanable_fouling', False, False, False), ('setpoint_only', False, False, False),
    ('combined_fouling_and_setpoint', False, False, False), ('combined_fouling_and_setpoint', True, False, False),
    ('cleanable_fouling', False, True, True), ('setpoint_only', False, True, True),
    ('combined_fouling_and_setpoint', True, True, True),
    ('normal_dev_01', False, True, True), ('normal_dev_08', False, True, True), ('normal_dev_09', False, True, True),
    ('normal_dev_02', False, True, True), ('normal_dev_04', False, True, True),
    ('normal_dev_05', False, True, True), ('normal_dev_06', False, True, True)])
def test_complete_graph_real_business_effects(monkeypatch, tmp_path, mechanism, reverse, collect, inspection_first):
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE', str(BUDGET))
    specs = [json.loads(s) for s in (DATA / 'private.jsonl').read_text().splitlines()]
    spec = next(s for s in specs if s['task_id'] == mechanism or
                (s['split'] == 'diagnostic' and s['normal_primary']['mechanism'] == mechanism))
    public = next(json.loads(s) for s in (DATA / 'public.jsonl').read_text().splitlines() if json.loads(s)['task_id'] == spec['task_id'])
    env = RunEnvironment('env_system_complete_' + uuid.uuid4().hex[:16])
    store, sim = env.initialize(spec['scenario']);store.close();sim.close()
    providers = {role: FunctionalBackend(tmp_path / (role + '.jsonl'))
                 for role in ('coordinator', 'monitoring', 'knowledge', 'workorder')}
    domain = DomainSession(env.run_id, rag=CachedRag(), providers=providers)
    domain.bootstrap(public)
    try:
        score = run_reference_case(domain, spec, providers, reverse, collect, inspection_first)
        assert score['success'], score['checks']
        assert score['semantic_knowledge_use'] == 'not_reviewed'
    finally:
        domain.close()


def test_workorder_approval_at_no_progress_boundary_reaches_interrupt(session):
    domain, _, providers = session
    domain.begin_expert('workorder')
    domain.expert_tool('workorder', 'propose_workorder', {
        'action': 'create_workorder',
        'arguments': {'site_id': 'MAIN', 'description': 'Approval boundary'},
    })
    submit(domain)
    created = domain.request_approval(domain.rt.state()['proposal']['id'])['pending']
    domain.grant(created)
    domain.execute(created)
    workorder = domain.snapshot()['current_workorders'][0]
    assert workorder['status'] == 'WAPPR'
    domain.begin_expert('workorder')
    domain.expert_tool('workorder', 'propose_workorder', {
        'action': 'approve_workorder', 'target_id': workorder['_id'], 'arguments': {},
    })
    submit(domain)
    proposal = domain.rt.state()['proposal']
    limit = domain.rt.meter.config['generation']['max_no_progress_visits']
    providers['coordinator'].replies = iter(
        [reply('read_record', {'kind': 'evidence_catalog'}) for _ in range(limit - 1)]
        + [reply('request_approval', {'proposal_id': proposal['id']}),
           reply('report_blocked', {'reason': 'Test ends after workorder transition'})]
    )
    graph = SystemAgents(domain)
    try:
        result = graph.invoke()
        assert result['__interrupt__']
        assert domain.rt.state()['lifecycle'] == 'WAITING_USER'
        assert domain.get_meta('no_progress_visits') == limit - 1
        assert domain.snapshot()['current_workorders'][0]['status'] == 'WAPPR'
        assert result['__interrupt__'][0].value['request']['proposal_hash'] == proposal['hash']
        result = graph.invoke(resume={'approve': True, 'proposal_hash': proposal['hash']})
        assert result['terminal']
        assert domain.snapshot()['current_workorders'][0]['status'] == 'APPR'
        assert domain.get_meta('no_progress_visits') == 1
    finally:
        graph.close()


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


def draft_inspection(domain):
    domain.begin_expert('workorder')
    result = domain.expert_tool('workorder', 'propose_control_plan', {'steps': [
        {'action': 'sim_stop', 'arguments': {}},
        {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}]})
    return result['plan']['hash']


def submit(domain, hypotheses=None):
    return domain.expert_tool('workorder', 'submit_expert_result', {
        'asset_id': 'SIM_CHILLER_01', 'summary': 'Engineering report',
        'evidence_ids': [], 'hypotheses': hypotheses or []})


def apply_inspection(domain):
    draft_inspection(domain);submit(domain)
    domain.request_approval('control_plan')
    pending = copy.deepcopy(domain.rt.state()['pending_question'])
    domain.grant(pending);domain.execute(pending)
    return next(e for e in domain.snapshot()['verified_effects'] if e['action'] == 'sim_inspect')


def test_executed_approval_returns_original_receipts_without_new_effects(session):
    domain, _, _ = session
    apply_inspection(domain)
    before = domain.rt.sim.read('SIM_CHILLER_01')
    result = domain.request_approval('control_plan')
    assert result['status'] == 'already_executed'
    assert len(result['receipts']) == 2
    assert all(r['status'] == 'succeeded' for r in result['receipts'])
    assert domain.rt.sim.read('SIM_CHILLER_01') == before
    feedback = domain.action_feedback('request_approval', {'proposal_id': 'control_plan'}, result)
    raw = domain.read_record(**feedback['result_ref'])
    assert raw['result'] == result and feedback['action'] == 'request_approval'


@pytest.mark.parametrize('action,arguments,limit', [
    ('read_record', {'kind': 'report', 'identity': 'not_existing'}, 3),
    ('read_record', {'kind': 'evidence_catalog'}, 5),
    ('wait_external', {'ticks': 1}, 3)])  # v4 rejects waiting with no time-resolvable condition.
def test_real_graph_quality_limits_do_not_spend_sixty_turns(session, action, arguments, limit):
    from industrial_agent.system_agents.domain import NoProgress
    domain, _, providers = session
    providers['coordinator'].replies = iter([reply(action, arguments) for _ in range(60)])
    graph = SystemAgents(domain)
    try:
        with pytest.raises(NoProgress):graph.invoke()
        assert providers['coordinator'].calls == limit
        assert domain.get_meta('no_progress_visits') == limit
    finally:graph.close()


def test_draft_cannot_inherit_previous_report_and_partial_report_is_explicit(session):
    domain, _, _ = session
    domain.begin_expert('workorder');submit(domain)
    draft_inspection(domain)
    with pytest.raises(ValueError):domain.request_approval('control_plan')
    partial = submit(domain, [{'id': 'unrelated', 'claim': 'candidate', 'status': 'not_a_valid_candidate_status'}])
    assert partial['status'] == 'partial' and partial['proposal_eligible']
    assert len(partial['rejected_claims']) == 1
    assert domain.request_approval('control_plan')['status'] == 'approval_requested'


def test_false_verified_report_cannot_authorize_draft(session):
    domain, _, _ = session
    draft_inspection(domain)
    with pytest.raises(ValueError, match='factual assertions were rejected'):
        submit(domain, [{'id': 'false', 'claim': 'fouling', 'status': 'verified_synthetic',
                         'verification_code': 'SYN_CONDENSER_FOULING', 'support_ids': []}])
    assert not domain.get_meta('delegation_report_status')['proposal_eligible']
    with pytest.raises(ValueError):domain.request_approval('control_plan')


def test_receipt_fact_registration_is_idempotent_and_not_model_retrieval(session):
    domain, _, _ = session
    effect = apply_inspection(domain)
    assert effect['verified_fact']['verification_code'] == 'SYN_CONDENSER_FOULING'
    eid = effect['evidence_id']; before = copy.deepcopy(domain.rt.state()['evidence'][eid])
    domain.begin_expert('monitoring')
    explicit = domain.expert_tool('monitoring', 'sim_get_operation', {'operation_id': effect['operation_id']})
    assert explicit['evidence_id'] == eid and domain.rt.state()['evidence'][eid] == before
    audit = [json.loads(s) for s in domain.audit_path.read_text().splitlines()]
    registration = [e for e in audit if e['kind'] == 'application_receipt_registered' and e['evidence_id'] == eid]
    assert len(registration) == 1 and registration[0]['model_tool_call'] is False


@pytest.mark.parametrize('bad', ['asset', 'task', 'type', 'version', 'code', 'ordinary_observation'])
def test_fact_support_rejects_wrong_receipt_or_reference(session, bad):
    from industrial_agent.state.inspection_facts import inspection_fact
    domain, _, _ = session
    effect = apply_inspection(domain); evidence = copy.deepcopy(domain.rt.state()['evidence'][effect['evidence_id']])
    op = dict(domain.rt.store.operation(effect['operation_id']))
    if bad == 'asset':evidence['asset_id'] = 'other_asset'
    if bad == 'task':op['task_id'] = 'other_task'
    if bad == 'type':evidence['content']['arguments']['inspection'] = 'pump'
    if bad == 'version':evidence['source_version'] = 'wrong_version'
    if bad == 'ordinary_observation':evidence['source_tool'] = 'sim_read_state'
    if bad != 'code':
        assert inspection_fact(domain.rt.state(), evidence, op) is None
    domain.begin_expert('workorder')
    with pytest.raises(ValueError, match='factual assertions were rejected'):
        submit(domain, [{'id': 'cause', 'claim': 'An explanatory paragraph need not copy the Chinese fact.',
            'status': 'verified_synthetic', 'verification_code': 'SYN_LOW_UPSTREAM_SUPPLY' if bad == 'code' else 'SYN_CONDENSER_FOULING',
            'support_ids': [] if bad != 'code' else [effect['evidence_id']]}])
    assert domain.get_meta('delegation_report_status')['rejected_claims']


def test_verified_machine_fact_keeps_interpretation_in_audit(session):
    domain, _, _ = session
    effect = apply_inspection(domain)
    domain.begin_expert('workorder')
    result = submit(domain, [{'id': 'cause', 'claim': 'Actual inspected cause, with explanation.',
        'status': 'verified_synthetic', 'verification_code': effect['verified_fact']['verification_code'],
        'support_ids': [effect['evidence_id']]}])
    assert result['result']['hypotheses'][0]['claim'] == effect['verified_fact']['claim']
    assert not result['rejected_claims']


def test_101_observations_bounded_in_both_initial_and_tool_context(session):
    domain, _, providers = session
    domain.control('wait_external', ticks=100)
    full = domain.rt.sim.public_state('SIM_CHILLER_01')
    assert len(full['observations']) == 101
    current = domain.snapshot()['current_device']
    assert len(current['observations']) == 3
    assert len(domain.read_record('evidence', current['observation_archive']['evidence_id'])['content']['observations']) == 101
    providers['monitoring'].replies = iter([
        {**reply('sim_read_state', {}), 'reasoning_content': 'R' * 38231},
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Read actual bounded view', 'evidence_ids': []})])
    graph = SystemAgents(domain)
    try:assert graph.expert('monitoring', 'Read current state')['expert_result_accepted']
    finally:graph.close()
    entries = [json.loads(s) for s in providers['monitoring'].trace.read_text().splitlines() if json.loads(s)['kind'] == 'scripted_request']
    second = entries[1]['messages']
    assert second[-2]['reasoning_content'] == 'R' * 38231
    tool = json.loads(second[-1]['content'])['data']
    assert len(tool['state']['observations']) == 3
    assert len(domain.read_record('evidence', tool['evidence_id'])['content']['observations']) == 101
    assert len(domain.rt.sim.public_state('SIM_CHILLER_01')['observations']) == 101


def test_oversized_active_reasoning_ends_delegation_without_resend(session):
    domain, _, providers = session
    providers['monitoring'].replies = iter([{**reply('sim_read_state', {}), 'reasoning_content': 'R' * 128001}])
    graph = SystemAgents(domain)
    try:
        result = graph.expert('monitoring', 'Observe')
        assert not result['expert_result_accepted'] and providers['monitoring'].calls == 1
        assert domain.rt.state()['budget']['unknown_usage_calls'] == 0
    finally:graph.close()


def test_unqualified_recovery_collection_never_repairs_or_certifies(session):
    domain, _, _ = session
    before = domain.rt.sim.read('SIM_CHILLER_01')
    result = domain.collect_recovery_window(max_ticks=3)
    after = domain.rt.sim.read('SIM_CHILLER_01')
    assert result['status'] == 'window_unqualified' and result['ticks_advanced'] <= 3
    assert not result['certificate_id'] and not domain.rt.state()['completion_certificates']
    assert after['industrial_operations'] == before['industrial_operations']
    assert domain.rt.state()['budget']['tool_calls'] > 0


@pytest.mark.parametrize('already_sampled', [0, 1])
def test_recovery_gap_survives_compaction_and_collection_issues_certificate(session, already_sampled):
    from industrial_agent.system_agents.context import project_coordinator_input

    domain, _, providers = session
    providers['coordinator'].replies = iter([
        reply('collect_recovery_window', {'max_ticks': 3}),
        reply('report_blocked', {'reason': 'Test ends after recovery verification'}),
    ])
    apply_inspection(domain)
    domain.begin_expert('workorder')
    domain.expert_tool('workorder', 'propose_control_plan', {'steps': [
        {'action': 'sim_maintenance', 'arguments': {'procedure': 'clean_condenser'}},
        {'action': 'sim_start', 'arguments': {}},
    ]})
    submit(domain)
    pending = domain.request_approval('control_plan')['pending']
    domain.grant(pending)
    domain.execute(pending)
    if already_sampled:
        domain.wait_short(ticks=1)

    projected = project_coordinator_input({'current': domain.coordinator_view()}, compact=True)
    recovery = projected['current']['current_requirements']['recovery']
    assert recovery['qualifying_distinct_samples'] == 1 + already_sampled
    assert recovery['required_samples'] == 3 and recovery['can_collect_more_samples']
    assert recovery['observation_evidence_id']
    graph = SystemAgents(domain)
    try:
        assert graph.invoke()['terminal']
    finally:
        graph.close()
    current = domain.coordinator_view()
    recovery = current['current_requirements']['recovery']
    assert recovery['qualifying_distinct_samples'] == 3
    assert recovery['window_qualifies'] and not recovery['can_collect_more_samples']
    assert recovery['valid_certificate_ids']
    assert providers['monitoring'].calls == 0


def test_monitoring_gap_survives_next_decision_until_inspection_approval(session):
    domain, _, providers = session
    gap = 'Actual inspection receipt is missing.'
    model = FunctionalBackend(domain.root / 'test-coordinator.jsonl')
    providers['coordinator'] = model

    def plan_after_monitoring(messages):
        view = json.loads(messages[-1]['content'])
        inspection = view['current']['current_requirements']['inspection']
        assert inspection['low_flow_observed_while_running']
        assert not inspection['applied_receipts'] and not inspection['can_wait_for_pending_inspection']
        assert view['report_gaps'][0]['gaps'] == [gap]
        assert view['report_gaps'][0]['report_ref'].startswith('report_')
        return reply('delegate_plan', {'goal': 'Draft the inspection needed to identify the cause'})

    def approve_inspection(messages):
        current = json.loads(messages[-1]['content'])['current']
        return reply('request_approval', {'proposal_id': current['ready_proposals'][0]['proposal_id']})

    model.queue = [reply('delegate_monitoring', {'goal': 'Observe low flow'}),
                   plan_after_monitoring, approve_inspection]
    providers['monitoring'].replies = iter([
        reply('sim_read_state', {}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Observed low flow.',
                                      'gaps': [gap], 'evidence_ids': []}),
    ])
    providers['workorder'].replies = iter([
        reply('propose_control_plan', {'steps': [
            {'action': 'sim_stop', 'arguments': {}},
            {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}},
        ]}),
        reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'Inspection draft prepared.',
                                      'evidence_ids': []}),
    ])
    graph = SystemAgents(domain)
    try:
        assert graph.invoke()['__interrupt__']
        assert len(domain.rt.state()['approved_plan']['steps']) == 2
        assert not domain.rt.state()['operations']
    finally:
        graph.close()


def test_budget_reservation_is_returned_to_coordinator_before_any_expert_send(session):
    domain, _, providers = session
    limit = 80_000
    domain.rt.meter.config['limits']['input_plus_output_tokens'] = limit
    domain.rt.meter.add(tokens=limit - 1)
    domain.start_progress()
    graph = SystemAgents(domain)
    try:
        result = graph._act({'decision': {'action': 'delegate_monitoring', 'arguments': {'goal': 'Observe'}}})
        from industrial_agent.system_agents.context import project_coordinator_input
        payload = project_coordinator_input({'current': domain.coordinator_view(),
                                             'last_result': result['feedback']}, compact=True)
        budget = payload['last_result']['budget_feedback']
        assert budget['error_code'] == 'TASK_BUDGET_RESERVATION_REJECTED'
        assert budget['request_sent'] is False
        assert budget['limits']['tokens']['remaining'] == 1
        assert budget['required_reservation_tokens'] == budget['input_bytes'] + budget['reserved_output_tokens']
        assert providers['monitoring'].calls == 0
        assert domain.rt.state()['budget']['tokens'] == limit - 1
    finally:
        graph.close()


def test_tool_call_pairs_are_preserved_and_orphans_rejected():
    from industrial_agent.system_agents.context import validate_pairs
    calls = [{'id': 'one'}, {'id': 'two'}]
    valid = [{'role': 'assistant', 'content': '', 'tool_calls': calls, 'reasoning_content': 'verbatim'},
             {'role': 'tool', 'content': '{}', 'tool_call_id': 'one'},
             {'role': 'tool', 'content': '{}', 'tool_call_id': 'two'}]
    validate_pairs(valid)
    for invalid in [valid[:2], valid[1:], valid + [valid[-1]]]:
        with pytest.raises(RuntimeError):validate_pairs(invalid)


def test_local_actual_token_count_includes_output_reserve_before_inference(tmp_path):
    import httpx
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.system_agents.context import ContextBudgetExhausted
    requests = []
    def transport(request):
        requests.append(request.url.path)
        assert request.url.path == '/v1/tokenize'
        return httpx.Response(200, json={'prompt_tokens': 30000, 'context': 32768, 'model': 'Qwen3-8B:base'})
    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'token_context.jsonl', transport=httpx.MockTransport(transport))
    backend.require_token_preflight = True
    with pytest.raises(ContextBudgetExhausted):backend.chat([{'role': 'user', 'content': 'x'}], max_tokens=4096)
    assert requests == ['/v1/tokenize'] and backend.last_request_sent is False


@pytest.mark.parametrize('engineering_kind', ['conflict', 'existing_marker'])
def test_runner_continues_quality_failure_then_stops_engineering(monkeypatch, tmp_path, engineering_kind):
    import importlib.util
    import sys
    from types import SimpleNamespace
    from industrial_agent.state.store import Conflict
    path = ROOT / 'scripts/industrial/run_system_agents_20261120.py'
    module_spec = importlib.util.spec_from_file_location('repair_runner_regression', path)
    runner = importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(runner)
    out = tmp_path / 'campaign';out.mkdir()
    private = [json.loads(s) for s in (DATA / 'private.jsonl').read_text().splitlines()]
    public = [json.loads(s) for s in (DATA / 'public.jsonl').read_text().splitlines()]
    selected = [s for s in private if s['split'] == 'dev'][:3]
    cases = []
    for index, spec in enumerate(selected):
        case = out / f'case_{index}';case.mkdir()
        plan = {'protocol': 'system_goal_agents_v3_20261124', 'run_id': 'env_repair_runner_' + uuid.uuid4().hex[:12], 'private': spec,
                'public': next(p for p in public if p['task_id'] == spec['task_id'])}
        (case / 'plan.json').write_text(json.dumps(plan));(case / 'control.json').write_text('{}')
        cases.append({'path': str(case), 'plan_sha256': runner.sha(case / 'plan.json'), 'control_sha256': runner.sha(case / 'control.json')})
    manifest = {'source_sha256': {}, 'api_profile_sha256': runner.PROFILE_SHA256,
                'task_data_sha256': {}, 'framework_versions': {}, 'coordinator': 'teacher',
                'cases': cases, 'operation_id': 'scripted_engineering_only'}
    (out / 'manifest.json').write_text(json.dumps(manifest))
    (out / 'operation_authorization.json').write_text(json.dumps({'user_authorized': True, 'scope': 'scripted test only; no API'}))
    monkeypatch.setattr(runner, 'sources', lambda: {})
    monkeypatch.setattr(runner, 'RoleProvider', lambda role, trace, *args: ScriptedBackend(
        [reply('read_record', {'kind': 'evidence_catalog'}) for _ in range(10)], trace))
    monkeypatch.setitem(sys.modules, 'rag_ablation', SimpleNamespace(ModeRagClient=lambda *a, **k: None))
    monkeypatch.setitem(sys.modules, 'industrial_agent.normal_knowledge_20261117', SimpleNamespace(
        NormalKnowledge=lambda *a: SimpleNamespace(metadata={'scripted_engineering_only': True}, close=lambda: None)))
    original = SystemAgents.invoke; invocations = []
    def invoke(graph, **kwargs):
        invocations.append(graph.domain.rt.env.run_id)
        if len(invocations) == 2:
            if engineering_kind == 'existing_marker':
                (out / 'STOP_REQUESTED.json').write_text(json.dumps({'classification': 'engineering_stop', 'original_marker': True}))
                graph.domain.check_stop()
            raise Conflict('explicit injected engineering conflict')
        return original(graph, **kwargs)
    monkeypatch.setattr(SystemAgents, 'invoke', invoke)
    result = runner.execute(out)
    assert [r['classification'] for r in result['records']] == ['quality_failure', 'engineering_stop']
    assert result['records'][0]['error']['kind'] == 'NoProgress'
    assert result['n'] == 2 and result['unstarted_count'] == 1
    assert (out / 'OPERATION_CLOSED.json').is_file()
    assert not (Path(cases[2]['path']) / 'raw.json').exists()
    if engineering_kind == 'existing_marker':
        assert json.loads((out / 'STOP_REQUESTED.json').read_text())['original_marker']
        assert result['records'][1]['error']['kind'] == 'EngineeringStop'
        assert (out / 'STOP_OBSERVED.json').is_file()


def test_unknown_effect_blocks_next_model_call(session):
    from industrial_agent.system_agents.domain import UnknownOperationResult
    domain, _, providers = session
    effect = apply_inspection(domain)
    # Explicit ledger fault after a real applied operation; never invent a
    # protected TaskState.operations field or create another business effect.
    domain.rt.store.connection.execute('UPDATE operations SET status=? WHERE operation_id=?',
                                       ('unknown', effect['operation_id']))
    domain.audit('engineering_fault_injection', operation_id=effect['operation_id'], status='unknown')
    graph = SystemAgents(domain)
    try:
        with pytest.raises(UnknownOperationResult):graph.invoke()
        assert providers['coordinator'].calls == 0
    finally:graph.close()


def test_unrelated_read_does_not_claim_blocker_resolved(session):
    domain, _, _ = session
    domain.start_progress()
    domain.blocker(ValueError('proposal cannot be approved'))
    domain.action_feedback('request_approval', {'proposal_id': 'bad'}, {'error': 'not_ready'}, rejected=True)
    domain.action_feedback('read_record', {'kind': 'evidence_catalog'}, {'entries': []})
    assert domain.last_blocker['status'] == 'current'
    assert domain.last_blocker['action'] == 'request_approval'


def test_explicit_large_record_reaches_next_coordinator_without_reference_loop(session):
    domain, _, providers = session
    original_text = '真实原文长记录 ' * 1000
    identity = domain.audit('explicit_large_source', original=original_text)
    original = domain.read_record('audit', identity)
    assert len(json.dumps(original, ensure_ascii=False).encode()) > 4096
    providers['coordinator'].replies = iter([
        reply('read_record', {'kind': 'audit', 'identity': identity}),
        reply('report_blocked', {'reason': 'Engineering test ends after actual explicit read'})])
    graph = SystemAgents(domain)
    try:
        result = graph.invoke();assert result['terminal']
    finally:graph.close()
    requests = [json.loads(line) for line in providers['coordinator'].trace.read_text().splitlines()
                if json.loads(line)['kind'] == 'scripted_request']
    actual = json.loads(requests[1]['messages'][-1]['content'])
    assert actual['last_result']['result'] == original
    assert not actual['last_result'].get('result_in_archive')
    assert all('result' not in row for row in actual['current']['recent_actions'])
    assert requests[1]['messages'][-1]['content'].count(original_text) == 1


def test_context_fallback_preserves_facts_and_explicit_read(session):
    from industrial_agent.system_agents.context import (
        ContextBudgetExhausted, fit_explicit_records, project_coordinator_input)

    domain, _, _ = session
    original = {'untouched': 'original record'}
    last = {'action': 'read_record', 'arguments': {'kind': 'history'}, 'result': original}
    ready = [{'proposal_id': 'current_draft'}]
    missing = [{'condition': 'completed_workorder'}]
    record = {'kind': 'audit', 'identity': 'previous_action'}
    payload = {'current': {'ready_proposals': ready, 'public_goal_missing_conditions': missing,
                           'reports': {'monitoring': {'report_ref': 'archived_report', 'summary': 'report text'}},
                           'recent_actions': [{'action': 'delegate_monitoring', 'status': 'accepted',
                                               'result_ref': record, 'result': {'summary': 'report text'}}]},
               'last_result': last}
    projected = project_coordinator_input(payload)
    assert projected['current']['recent_actions'][0]['result_ref'] == record
    assert 'report text' not in json.dumps(projected)

    class TightWindow:
        def check_context_capacity(self, body):
            if json.loads(body['messages'][0]['content'])['current']['recent_actions']:
                raise ContextBudgetExhausted('fixture with tight tokenizer limit')

    wire = [{'role': 'user', 'content': json.dumps(projected)}]
    fitted, _ = fit_explicit_records(domain, TightWindow(), wire, {'max_tokens': 8192},
                                  compact_coordinator=True)
    context = json.loads(fitted[0]['content'])
    assert context['last_result']['result'] == original
    assert context['current']['ready_proposals'] == ready
    assert context['current']['public_goal_missing_conditions'] == missing
    assert context['current']['reports']['monitoring']['report_ref'] == 'archived_report'


def test_repeated_monitoring_on_unchanged_stopped_device_is_allowed(session):
    domain, _, providers = session
    goal = 'Read the current alarms'
    current = domain.coordinator_view()
    current['current_device']['operating_mode'] = 'STOPPED'
    current['wait_context']['can_wait'] = False
    current['recent_actions'] = [{'action': 'delegate_monitoring', 'arguments': {'goal': goal},
                                  'status': 'accepted', 'business_changes': [],
                                  'device_revision': current['current_device']['_rev']}]
    providers['coordinator'].replies = iter([reply('delegate_monitoring', {'goal': goal})])
    domain.coordinator_view = lambda: current
    graph = SystemAgents(domain)
    try:
        assert graph._coordinate({})['decision'] == {'action': 'delegate_monitoring', 'arguments': {'goal': goal}}
    finally:
        graph.close()
    assert providers['coordinator'].calls == 1
    assert not domain.rt.state()['operations']


@pytest.mark.parametrize('complete_correction', [True, False])
def test_local_output_exhaustion_uses_only_remaining_decision_call(session, tmp_path, complete_correction):
    import httpx
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.provider import IncompleteResponseError

    domain, _, providers = session
    requests = []

    def transport(request):
        body = json.loads(request.content)
        if request.url.path == '/v1/tokenize':
            return httpx.Response(200, json={'prompt_tokens': 1000, 'context': 40960, 'model': body['model']})
        requests.append(body)
        assert body['max_tokens'] == 8192
        if len(requests) == 1 or not complete_correction:
            message = {'role': 'assistant', 'content': ''}
            reason, completion = 'length', 8192
        else:
            message = reply('delegate_plan', {'goal': 'Inspect conditions for this engineering test'})
            reason, completion = 'tool_calls', 30
        return httpx.Response(200, json={'model': body['model'], 'choices': [
            {'message': message, 'finish_reason': reason}], 'usage': {
            'prompt_tokens': 1000, 'completion_tokens': completion, 'total_tokens': 1000 + completion}})

    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'local.jsonl',
                               transport=httpx.MockTransport(transport), coordinator_output_reserve=8192)
    backend.require_token_preflight = True
    providers['coordinator'] = backend
    graph = SystemAgents(domain)
    try:
        if complete_correction:
            assert graph._coordinate({})['decision']['action'] == 'delegate_plan'
        else:
            with pytest.raises(IncompleteResponseError):
                graph._coordinate({})
    finally:
        graph.close()
    assert len(requests) == 2
    correction = json.loads(requests[1]['messages'][-1]['content'])
    assert correction['decision_feedback']['error_code'] == 'COORDINATOR_OUTPUT_LIMIT'
    assert domain.rt.state()['budget']['tokens'] == 9192 + (1030 if complete_correction else 9192)
    assert domain.rt.state()['budget']['coordinator_steps'] == 2
    assert not domain.rt.state()['operations']


def test_engineering_stop_is_not_misreported_as_user_request(session):
    from industrial_agent.system_agents.domain import EngineeringStop
    domain, _, providers = session
    (domain.root / 'STOP_REQUESTED.json').write_text(json.dumps({'classification': 'engineering_stop'}))
    graph = SystemAgents(domain)
    try:
        with pytest.raises(EngineeringStop):graph.invoke()
        assert providers['coordinator'].calls == 0
    finally:graph.close()


def test_search_returns_the_registered_read_reference_and_rejects_wrong_guard(session):
    domain, _, _ = session
    domain.begin_expert('knowledge')
    found = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY})
    item = found['evidence'][0]
    evidence = domain.rt.state()['evidence'][item['evidence_id']]
    assert item['source_content_hash'] == evidence['source_version']
    assert item['source_content_hash'] != evidence['content_hash']
    before = copy.deepcopy(evidence)
    # The real failure used the original chunk hash as an envelope hash. Reject
    # the argument, never silently swap it or claim that a source changed.
    with pytest.raises(ValueError, match='guard was not published') as captured:
        domain.expert_tool('knowledge', 'read_evidence', {'evidence_id': item['evidence_id'],
            'expected_content_hash': item['source_content_hash']})
    from industrial_agent.state.store import Conflict
    assert not isinstance(captured.value, Conflict)
    assert domain.rt.state()['evidence'][item['evidence_id']] == before
    read = domain.expert_tool('knowledge', 'read_evidence', item['read_reference'])
    assert read['id'] == evidence['id'] and read['evidence_hash'] == evidence['content_hash']
    assert not domain.rt.state()['operations']


@pytest.mark.parametrize('reference_origin', ['search', 'rejected_read_feedback'])
def test_real_published_source_change_still_stops_engineering(session, reference_origin):
    from industrial_agent.state.protocol import record_evidence
    from industrial_agent.state.store import Conflict
    domain, _, _ = session
    domain.begin_expert('knowledge')
    found = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY})
    item = found['evidence'][0];old = domain.rt.state()['evidence'][item['evidence_id']]
    if reference_origin == 'rejected_read_feedback':
        domain.advertised_sources.clear()
        with pytest.raises(ValueError, match='guard was not published'):
            domain.expert_tool('knowledge', 'read_evidence', {'evidence_id':item['evidence_id'],
                'expected_content_hash':'unpublished_hash'})
    content = copy.deepcopy(old['content']);content['text'] = 'Explicit engineering source revision'
    record_evidence(domain.rt.store, 'task', old['source_tool'], old['source_id'], 'engineering_new_revision', content)
    from industrial_agent.system_agents.contracts import ToolContractError
    with pytest.raises(ToolContractError) as stale:
        domain.expert_tool('knowledge', 'read_evidence', item['read_reference'])
    assert stale.value.code == 'STALE_SOURCE_REFERENCE'
    assert domain.read_source(stale.value.details['read_reference'])['content'] == content
    assert not domain.rt.state()['operations']


def test_actual_failure_replay_is_rejected_then_corrected_by_model(session):
    domain, _, providers = session
    reference = {}
    def malformed_read(messages):
        found = json.loads(messages[-1]['content'])['data']
        item = found['evidence'][0]
        reference.update(item['read_reference'])
        return reply('read_evidence', {'source_ref': 'unpublished_reference'})
    def corrected_read(messages):
        feedback = json.loads(messages[-1]['content'])
        assert feedback['accepted'] is False
        assert feedback['error_code'] == 'INVALID_SOURCE_REFERENCE'
        return reply('read_evidence', reference)
    providers['knowledge'] = FunctionalBackend(providers['knowledge'].trace)
    domain.rt.providers['knowledge'] = providers['knowledge']
    providers['knowledge'].queue = [reply('search_fault_docs', {'query':QUERY}), malformed_read, corrected_read,
                                   scripted_final(domain,'knowledge')]
    graph = SystemAgents(domain)
    try:assert graph.expert('knowledge','Retrieve and actually read applicable sources')['expert_result_accepted']
    finally:graph.close()
    assert providers['knowledge'].calls == 4
    assert domain.rt.state()['budget']['unknown_usage_calls'] == 0
    assert not domain.rt.state()['operations']


def test_workorder_entry_validates_scope_draft_and_live_revision(session):
    from urllib.parse import quote
    from industrial_agent.system_agents.contracts import ToolContractError

    domain, _, providers = session
    asset = domain.rt.state()['asset_id']
    unrelated = {'_id': 'unrelated-comp', 'assetnum': asset, 'status': 'COMP', 'type': 'workorder'}
    domain.rt.wo.client.put(unrelated['_id'], json=unrelated).raise_for_status()
    missing, proof = domain.rt.maintenance_completion(domain.rt.state())
    assert proof is None and any(g['condition'] == 'verified_workorder_close' for g in missing)

    graph = SystemAgents(domain)
    try:
        tools = {tool.name for tool in graph._coordinator_tools()}
        assert {'delegate_workorder_transition', 'delegate_plan'} <= tools
        providers['workorder'].replies = iter([reply('propose_workorder', {
            'action': 'create_workorder', 'arguments': {'site_id': 'MAIN', 'description': 'Current task'}})])
        result = graph._perform_action({'decision': {'action': 'delegate_workorder_transition', 'arguments': {}}})
        assert result['feedback']['handoff']['verified_by'] == 'program'
        assert providers['workorder'].calls == 1
        handoff = result['feedback']['handoff']['record']
        assert handoff['asset_id'] == asset and handoff['workorder_id'] is None
        assert 'request_approval' in {tool.name for tool in graph._coordinator_tools()}
        with pytest.raises(ToolContractError) as blocked:
            domain.workorder_transition()
        assert blocked.value.details['current_transition']['ready_proposal_refs'][0]['proposal_hash'] == handoff['proposal_hash']
        pending = domain.request_approval(handoff['proposal_id'])['pending']
        assert not domain.rt.state()['operations']
        domain.grant(pending)
        applied = domain.execute(pending)
        target = applied['target_id']
        assert applied['status'] == 'succeeded' and domain.rt.wo.read(target)['status'] == 'WAPPR'
        prior = domain.workorder_transition(target)
        current = domain.rt.wo.read(target)
        domain.rt.wo.client.put(quote(target, safe=''), json={**current, 'description': 'Revised'}).raise_for_status()
        with pytest.raises(ToolContractError) as stale:
            domain.workorder_transition(target, expected=prior)
        transition = stale.value.details['current_transition']
        assert transition['revision'] != prior['revision'] and transition['transition'] == 'approve_workorder'
        providers['workorder'].replies = iter([reply('propose_workorder', {
            'action': 'approve_workorder', 'target_id': target, 'arguments': {}})])
        result = graph._perform_action({'decision': {'action': 'delegate_workorder_transition',
                                                    'arguments': {'workorder_id': target}}})
        ref = result['feedback']['handoff']['proposal_ref']
        assert domain.snapshot()['ready_proposals'][0]['proposal_ref'] == ref
        pending = domain.request_approval(ref['proposal_id'])['pending']
        providers['coordinator'].replies = iter([reply('report_blocked', {'reason': 'End stale-approval fixture'})])
        assert graph.invoke()['__interrupt__']
        current = domain.rt.wo.read(target)
        domain.rt.wo.client.put(quote(target, safe=''), json={**current, 'description': 'Changed again'}).raise_for_status()
        assert graph.invoke(resume={'approve': True, 'proposal_hash': pending['proposal_hash']})['terminal']
        assert domain.rt.wo.read(target)['status'] == 'WAPPR'
        assert domain.rt.state()['approval'] is None
        assert len(domain.rt.state()['operations']) == 1
    finally:
        graph.close()


@pytest.mark.parametrize(('remaining', 'prompt'), [(47491, 16493), (47788, 16942), (39287, 13819)])
def test_local_budget_uses_exact_tokenized_request(session, tmp_path, remaining, prompt):
    import httpx
    from industrial_agent.backends import LocalHTTPBackend

    domain, _, _ = session
    requests = []
    meter = domain.rt.meter
    spent = meter.config['limits']['input_plus_output_tokens'] - remaining
    meter.add(tokens=spent)

    def transport(request):
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.path.endswith('/tokenize'):
            return httpx.Response(200, json={'prompt_tokens': prompt, 'context': 40960, 'model': body['model']})
        assert domain.rt.state()['budget']['tokens'] == spent + prompt + 8192
        return httpx.Response(200, json={'model': body['model'], 'choices': [
            {'message': {'role': 'assistant', 'content': 'ok'}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': prompt + 5, 'completion_tokens': 27, 'total_tokens': prompt + 32}})

    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'local.jsonl',
                               transport=httpx.MockTransport(transport), generation_options={'seed': 73})
    backend.require_token_preflight = True
    messages = [{'role': 'system', 'content': 'Example template'},
                {'role': 'user', 'content': '测' * 18000}]
    tools = [{'type': 'function', 'function': {'name': 'example'}}]
    meter.chat(backend, messages, tools=tools, max_tokens=8192)
    assert [path for path, _ in requests] == ['/v1/tokenize', '/v1/chat/completions']
    assert requests[0][1] == requests[1][1]
    assert requests[1][1]['tools'] == tools and requests[1][1]['seed'] == 73
    assert domain.rt.state()['budget']['tokens'] == spent + prompt + 32
    assert domain.rt.state()['budget']['api_calls'] == 0


@pytest.mark.parametrize('failure', ['insufficient', 'unsent', 'unknown'])
def test_local_budget_reservation_failure_and_send_state(session, tmp_path, failure):
    import httpx
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.budget import BudgetReservationRejected
    from industrial_agent.provider import UsageUnverified

    domain, _, _ = session
    paths = []
    meter = domain.rt.meter
    remaining = 40 if failure == 'insufficient' else 20000
    spent = meter.config['limits']['input_plus_output_tokens'] - remaining
    meter.add(tokens=spent)

    def transport(request):
        paths.append(request.url.path)
        if request.url.path.endswith('/tokenize'):
            return httpx.Response(200, json={'prompt_tokens': 9000, 'context': 40960, 'model': 'Qwen3-8B:base'})
        error = httpx.ConnectError if failure == 'unsent' else httpx.ReadTimeout
        raise error('fixture transport failure', request=request)

    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'local.jsonl',
                               transport=httpx.MockTransport(transport))
    backend.require_token_preflight = True
    args = (backend, [{'role': 'user', 'content': 'Observe'}])
    if failure == 'insufficient':
        with pytest.raises(BudgetReservationRejected) as blocked:
            meter.chat(*args, max_tokens=8192)
        assert blocked.value.feedback['request_sent'] is False
        assert blocked.value.feedback['limits']['tokens']['remaining'] == remaining
        assert blocked.value.feedback['required_reservation_tokens'] == 17192
        assert paths == ['/v1/tokenize']
    else:
        with pytest.raises(httpx.RequestError):
            meter.chat(*args, max_tokens=8192)
        assert paths == ['/v1/tokenize', '/v1/chat/completions']
    budget = domain.rt.state()['budget']
    assert budget['tokens'] == spent + (17192 if failure == 'unknown' else 0)
    assert budget['unknown_usage_calls'] == int(failure == 'unknown')
    if failure == 'unknown':
        with pytest.raises(UsageUnverified):
            domain.check_stop()


def test_local_budget_correction_retokenizes_compacted_request(session, monkeypatch, tmp_path):
    import httpx
    from industrial_agent.backends import LocalHTTPBackend

    domain, _, providers = session
    original_view = domain.coordinator_view
    monkeypatch.setattr(domain, 'coordinator_view', lambda: {
        **original_view(), 'historical_certificate_ids': ['completion_' + str(i) * 32 for i in range(80)]})
    meter = domain.rt.meter
    spent = meter.config['limits']['input_plus_output_tokens'] - 15000
    meter.add(tokens=spent)
    tokenized = []
    sent = []

    def transport(request):
        body = json.loads(request.content)
        payload = json.loads(body['messages'][-1]['content'])
        if request.url.path.endswith('/tokenize'):
            tokenized.append(body)
            count = 12000 if 'decision_feedback' not in payload else 4000
            return httpx.Response(200, json={'prompt_tokens': count, 'context': 40960, 'model': body['model']})
        sent.append(body)
        assert payload['decision_feedback']['required_reservation_tokens'] == 20192
        assert payload['decision_feedback']['request_sent'] is False
        assert 'historical_certificate_ids' not in payload['current']
        return httpx.Response(200, json={'model': body['model'], 'choices': [
            {'message': reply('delegate_monitoring', {'goal': 'Verify the current device'}), 'finish_reason': 'tool_calls'}],
            'usage': {'prompt_tokens': 4000, 'completion_tokens': 50, 'total_tokens': 4050}})

    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'local.jsonl',
                               transport=httpx.MockTransport(transport), coordinator_output_reserve=8192)
    backend.require_token_preflight = True
    providers['coordinator'] = backend
    graph = SystemAgents(domain)
    try:
        assert graph._coordinate({})['decision']['action'] == 'delegate_monitoring'
    finally:
        graph.close()
    assert len(tokenized) == 2 and sent == [tokenized[-1]]
    assert tokenized[0] != tokenized[1]
    assert domain.rt.state()['budget']['tokens'] == spent + 4050
    assert domain.rt.state()['budget']['coordinator_steps'] == 2
