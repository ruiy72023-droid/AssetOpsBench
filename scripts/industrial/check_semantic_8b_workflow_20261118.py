"""Scripted train-side complete expert loops, exact approvals, zero model/API calls.

Reuse hash-bound real retrieval excerpts; do not rerun retrieval ranking or label
this reference policy as a model demonstration. All decisions are explicit script.
"""
import argparse
import copy
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'scripts/industrial')]
from industrial_agent.api_sizing import input_bytes
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.expert_context import restore_messages
from industrial_agent.semantic_runtime_8b_20261118 import SemanticRuntime as NormalRuntime
from industrial_agent.rag.retrieval import condition_check
from industrial_agent.schemas import Action
from industrial_agent.benchmark import read_run
from industrial_agent.normal_scoring_20261117 import score_normal
from checkpoint_episode import save_episode_checkpoint

BASE = ROOT / 'artifacts/industrial/normal_primary_20261117'
DATA = ROOT / 'data/industrial/normal_primary_20261117'
QUERY = 'LOW_CONDENSER_FLOW 冷凝器流量异常 检查 清洗 运行目标 参数 恢复反馈'
CACHED = BASE / 'current_report_repair_v1/reachability/case_01/raw.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def reply(name, arguments):
    return {'role': 'assistant', 'content': None, 'tool_calls': [{
        'id': 'script_' + uuid.uuid4().hex, 'type': 'function',
        'function': {'name': name, 'arguments': json.dumps(arguments, ensure_ascii=False)}}]}


class CachedRetrieval:
    def __init__(self):
        source = json.loads(CACHED.read_text())
        self.result = next(e['result'] for e in source['trace'] if
                           e.get('kind') == 'tool_result' and e.get('name') == 'search_fault_docs')

    def search(self, asset, query):
        assert query == QUERY, 'Only this exact cached query is audited'
        result = copy.deepcopy(self.result)
        for c in result['evidence']:
            c.pop('evidence_id', None)
            assert condition_check(asset, c)['status'] == 'CONFIRMED'
        for key in ('evidence_id', 'retrieval_evidence_id'):
            result.pop(key, None)
        return result


class CapacityBackend:
    backend = 'scripted'
    model = 'SCRIPTED_TEST_ONLY'
    max_tokens = 16384
    calls = 0

    def __init__(self, role, records):
        self.role, self.records, self.queue = role, records, []
        self.last = None

    def chat(self, messages, **options):
        self.calls += 1
        options = {k: v for k, v in options.items() if not k.startswith('_')}
        body = {'model': 'glm-5.3-flash', 'max_tokens': 16384, 'stream': False,
                'temperature': 0, 'thinking': {'type': 'enabled'}, 'reasoning_effort': 'max', **options}
        size = input_bytes(messages, body)
        self.records.append({'role': self.role, 'request': self.calls, 'bytes': size})
        assert size <= 128000, 'Scripted complete path exceeds unchanged cap'
        decoded = restore_messages(messages)
        context = json.loads(decoded[1]['content'])
        assert 'historical_expert_reports' in context
        assert all('summary' not in r and 'gaps' not in r for r in
                   context['state'].get('expert_results', {}).values())
        if decoded[-1]['role'] == 'tool':
            self.last = json.loads(decoded[-1]['content'])
            assert not self.last.get('error_kind'), self.last
        step = self.queue.pop(0)
        message = step(self, decoded) if callable(step) else step
        return message, {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}


def final(backend, messages):
    return reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01',
                 'summary': 'Reference capacity policy: actual tool receipt saved; no model reasoning.',
                 'evidence_ids': [backend.last['evidence_id']] if isinstance(backend.last,dict) and backend.last.get('evidence_id') else []})


def main(out, budget_profile=None):
    out.mkdir(exist_ok=False)
    selected_budget = Path(budget_profile or ROOT / 'configs/industrial/normal_8b_field_dependencies_candidate_20261118.yaml').resolve()
    os.environ['INDUSTRIAL_BUDGET_PROFILE'] = str(selected_budget)
    tasks = [t for t in map(json.loads, (DATA / 'private.jsonl').read_text().splitlines()) if t['split'] == 'train']
    public = {p['task_id']: p for p in map(json.loads, (DATA / 'public.jsonl').read_text().splitlines())}
    cases = [(t, False) for t in tasks] + [(next(t for t in tasks if t['normal_primary']['mechanism'] == 'combined_fouling_and_setpoint'), True)]
    results = []
    for index, (spec, reverse) in enumerate(cases, 1):
        case = out / ('case_%02d' % index)
        case.mkdir()
        env = RunEnvironment('env_expert_capacity_' + uuid.uuid4().hex[:16])
        store, sim = env.initialize(spec['scenario'])
        store.close()
        sim.close()
        records = []
        providers = {role: CapacityBackend(role, records) for role in
                     ('coordinator', 'monitoring', 'knowledge', 'workorder')}
        rt = NormalRuntime(env.run_id, rag=CachedRetrieval(), providers=providers)
        rt.prompt_variant = 'chinese'
        p = public[spec['task_id']]
        error = None
        try:
            rt.bootstrap_task(p['goal'], p['kind'], p['permissions'], structured_intent={
                'asset_id': p['asset_id'], 'goal': p['goal'], 'kind': p['kind'], 'constraints': ['synthetic_only']})

            def dispatch(action, **kw):
                view = rt.public_state()
                messages = rt.coordinator_messages([], view, Action.model_json_schema())
                body = {'model': 'glm-5.3', 'max_tokens': 4096, 'stream': False,
                        'temperature': 0, 'response_format': {'type': 'json_object'},
                        'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low'}
                n = input_bytes(messages, body)
                with (case/'coordinator_messages.jsonl').open('a') as stream:
                    stream.write(json.dumps({'messages':messages,'output_reserve':4096},ensure_ascii=False)+'\n')
                records.append({'role': 'coordinator', 'bytes': n})
                assert n <= 128000
                a = Action(task_id='task', state_version=view['state_version'], action=action, **kw)
                rt.event('coordinator_action', action=a.model_dump(), reference_policy=True)
                value = rt.dispatch(a, view['state_version'])
                rt.event('action_result', action=action, result=value, reference_policy=True)
                return value

            def tool(role, name, args):
                backend = providers[role]
                backend.queue = [reply(name, args), final]
                extra = {}
                if role == 'workorder':
                    extra['workorder_intent'] = ('execute_control_plan' if name == 'execute_control_plan' else
                        'execute_workorder' if name == 'execute_workorder' else 'read_or_propose')
                    if name in ('execute_control_plan', 'execute_workorder'):
                        extra['proposal_id'] = 'control_plan' if name == 'execute_control_plan' else args['proposal_id']
                dispatch('delegate_' + role, instruction='Reference capacity check; use the advertised tools within the typed delegation.', **extra)
                assert not backend.queue
                return backend.last

            observed = tool('monitoring', 'sim_read_state', {})['state']
            k = providers['knowledge']
            wanted = []

            def reads(backend, messages):
                chunks = backend.last['evidence']
                wanted.extend(c['evidence_id'] for c in chunks)
                calls = []
                for c in chunks:
                    if 'full_content_tool' in c:
                        args = {key: value for key, value in c['full_content_tool'].items() if key != 'name'}
                        calls.extend(reply('read_evidence', args)['tool_calls'])
                assert calls
                return {'role': 'assistant', 'content': None, 'tool_calls': calls}

            def cite(backend, messages):
                return reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01',
                    'summary': 'Reference policy read actual OEM and project originals; candidate support only.',
                    'evidence_ids': wanted})

            k.queue = [reply('search_fault_docs', {'query': QUERY}), reads, cite]
            dispatch('delegate_knowledge', instruction='Retrieve and read the necessary OEM and project sources; no root-cause claim.')
            assert not k.queue

            def wo(action, args, target=None):
                proposal = tool('workorder', 'propose_workorder', {'action': action, 'arguments': args,
                                   **({'target_id': target} if target else {})})['proposal']
                dispatch('request_approval', proposal_id=proposal['id'])
                rt.approve_pending('批准当前明确方案 ' + proposal['hash'])
                result = rt.last_automatic_execution_result
                assert result['status'] == 'succeeded'
                return result['target_id']

            def plan(steps):
                tool('workorder', 'propose_control_plan', {'steps': steps})
                dispatch('request_approval', proposal_id='control_plan')
                rt.approve_pending('批准当前明确方案 ' + rt.state()['approved_plan']['hash'])
                result = rt.last_automatic_execution_result
                assert result['execution'] == 'applied'

            target = wo('create_workorder', {'site_id': 'MAIN', 'description': 'Scripted expert capacity reference'})
            for action in ('approve_workorder', 'start_workorder'):
                wo(action, {}, target)
            plan([{'action': 'sim_stop', 'arguments': {}},
                  {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}])
            receipt = next(r for r in rt.sim.read(p['asset_id'])['industrial_operations'].values() if r['action'] == 'sim_inspect')
            tool('monitoring', 'sim_get_operation', {'operation_id': receipt['operation_id']})
            tool('monitoring', 'sim_read_state', {})
            steps = []
            if receipt['inspection_result']['finding_code'] == 'SYN_CONDENSER_FOULING':
                steps.append({'action': 'sim_maintenance', 'arguments': {'procedure': 'clean_condenser'}})
            public_target = float(p['goal'].split('temperature_setpoint=')[1].split('，')[0])
            if observed['parameters']['temperature_setpoint'] != public_target:
                steps.append({'action': 'sim_set_parameter', 'arguments': {'point': 'temperature_setpoint', 'value': public_target}})
            if reverse:
                steps.reverse()
            steps.append({'action': 'sim_start', 'arguments': {}})
            plan(steps)
            # Device configuration changes invalidate the old knowledge binding.
            # Refresh applicable knowledge before issuing a new completion certificate.
            tool('monitoring', 'sim_read_state', {})
            k.queue = [reply('search_fault_docs', {'query': QUERY}), reads, cite]
            wanted.clear()
            dispatch('delegate_knowledge', instruction='Refresh source applicability after actual control/configuration changes; retain candidate-only claims.')
            assert not k.queue
            dispatch('wait_external', ticks=3)
            feedback = tool('monitoring', 'verify_feedback', {})
            assert feedback['effect'] == 'restored'
            wo('close_workorder', {'certificate_id': feedback['certificate_id']}, target)
            dispatch('finish', lifecycle='COMPLETED', instruction='Reference policy verified actual feedback and workorder completion.')
        except Exception as exc:
            error = {'kind': type(exc).__name__, 'message': str(exc)}
            state = rt.state()
            if state['lifecycle'] == 'RUNNING':
                rt.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
                    event_kind='scripted_capacity_reference_stopped', lifecycle='FAILED_BLOCKED', outcome=error)
            write(case / 'first_error.json', error)
        finally:
            rt.close()
        bundle = read_run(env.run_id)
        score = score_normal(bundle, spec)
        save_episode_checkpoint(env.run_id, case / 'checkpoint')
        result = {'task_id': spec['task_id'], 'run_id': env.run_id, 'reverse_valid_remedy_order': reverse,
                  'error': error, 'program_success_reference_only': score['program_success'],
                  'failed_checks': [k for k, v in score['checks'].items() if not v], 'requests': records,
                  'max_request_bytes': max(r['bytes'] for r in records), 'source': 'scripted_reference_not_teacher'}
        write(case / 'result.json', result)
        results.append(result)
        if error or not score['program_success']:
            break  # Diagnose first engineering defect; do not retry a failed case.
    paths = [Path(__file__), CACHED, DATA / 'public.jsonl', DATA / 'private.jsonl',
             selected_budget]
    paths += sorted((ROOT / 'src/industrial_agent').rglob('*.py'))
    report = {'status': 'passed' if len(results) == 4 and all(r['program_success_reference_only'] and not r['error'] for r in results) else 'stopped_for_analysis',
              'cases': results, 'model_or_external_calls': 0, 'new_training_rows': 0,
              'max_request_bytes': max(r['max_request_bytes'] for r in results),
              'sizing_includes_tools_and_1024_overhead': True,
              'scope': 'Actual normal Runtime expert loops, native schemas, gateways and CouchDB. '
                       'Exact approvals. Cached hash-bound real retrieval and explicit scripted choices; '
                       'not model reasoning, fresh retrieval ranking, teacher data or future capacity guarantee. Exact approved payloads execute automatically; no model execution-mode selection.',
              'prior_failed_reference': str(BASE / 'normal_expert_capacity_v2/report.json'),
              'source_files': {str(p.resolve()): sha(p) for p in paths}}
    write(out / 'report.json', report)
    print(json.dumps({k: v for k, v in report.items() if k not in ('cases', 'source_files')}, ensure_ascii=False, indent=2))
    assert report['status'] == 'passed'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--budget-profile', type=Path)
    parser.add_argument('--task-data',type=Path,required=True)
    args = parser.parse_args()
    DATA=args.task_data.resolve()
    main(args.out.resolve(), args.budget_profile)
