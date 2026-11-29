"""Upstream read tools, trajectory persistence and offline scorer integration.

All writes remain behind the project's exact-approval gateway. Offline scorers
recompute authoritative state and consume saved reviews; they never call an LLM.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
import hashlib
import json
from pathlib import Path

from agent.models import Trajectory, TurnRecord, ToolCall
from observability.persistence import persist_trajectory
from evaluation.models import Scenario, ScorerResult
from evaluation.scorers import register
from evaluation.evaluator import Evaluator
from benchmark.scenario_suite_runner import model_dir_name
from servers.wo.workorders import list_workorders
from industrial_agent.normal_scoring_20261117 import score_normal
from .contracts import ToolContractError


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def native_workorder_list(domain):
    class ReadDatabase:
        async def find(self, selector, *, limit=1000000, fields=None):
            response = domain.rt.wo.client.post('_find', json={'selector': selector, 'limit': limit, **({'fields': fields} if fields else {})})
            response.raise_for_status()
            return response.json()['docs']
    result = asyncio.run(list_workorders(ReadDatabase(), asset_num=domain.rt.state()['asset_id'], page_size=50))
    if not result['success']:
        raise RuntimeError(result['error_code'] + ': ' + result['error'])
    data = result['data']
    if data['totalCount'] > len(data['workorders']):
        raise ToolContractError('WORKORDER_QUERY_REQUIRES_PAGING', 'Task workorder query exceeds the bounded first page.', total_count=data['totalCount'])
    # Upstream hides _rev; read it authoritatively for the existing CAS contract.
    data['workorders'] = [domain.rt.wo.read(row['_id']) for row in data['workorders']]
    return data


def export_episode(case, plan, directory):
    case, directory = Path(case), Path(directory)
    audit = case / 'system_agent_audit.jsonl'
    entries = [json.loads(line) for line in audit.read_text().splitlines()]
    requests = {row['id']: row['request'] for row in entries if row['kind'] == 'model_request'}
    trajectory = Trajectory()
    extensions = []
    calls = {}
    for row in entries:
        if row['kind'] != 'model_response':
            continue
        req = requests[row['call_id']]
        scope = (req['role'], req.get('delegation_id'))
        for message in req['messages']:
            if message['role'] == 'tool':
                target = calls.get((*scope, message['tool_call_id']))
                if target is not None:
                    target.output = message['content']
        response = row['response']
        tools = []
        for call in response.get('tool_calls', []):
            raw_args = call['function']['arguments']
            try:
                args = json.loads(raw_args)
            except (ValueError, TypeError):
                args = {'raw_arguments': raw_args, 'parse_error': True}
            if not isinstance(args, dict):
                args = {'raw_arguments': raw_args, 'invalid_argument_shape': True}
            tools.append(ToolCall(name=call['function']['name'], input=args, id=call['id']))
        for tool in tools:
            calls[(*scope, tool.id)] = tool
        usage = row.get('usage') or {}
        trajectory.turns.append(TurnRecord(index=len(trajectory.turns), text=response.get('content') or '', tool_calls=tools,
            input_tokens=usage.get('prompt_tokens', 0), output_tokens=usage.get('completion_tokens', 0)))
        extensions.append({'role': req['role'], 'delegation_id': req.get('delegation_id'), 'audit_call_id': row['call_id'],
                           'reasoning_content': response.get('reasoning_content'), 'usage_reported': bool(row.get('usage'))})
    # The final accepted submit has no following model request. Its exact output
    # is recorded separately by the graph and must not be invented here.
    for row in entries:
        if row['kind'] == 'agent_tool_feedback':
            target = calls.get((row['role'], row['delegation_id'], row['tool_call_id']))
            if target is not None and target.output is None:
                target.output = row['content']
    serial = asdict(trajectory)
    for turn, extra in zip(serial['turns'], extensions):
        turn.update(extra)
    model = next((req['model'] for req in requests.values() if req['role'] == 'coordinator'), 'unknown')
    score = json.loads((case / 'result.json').read_text())
    answer = json.dumps({'lifecycle': json.loads((case / 'raw.json').read_text())['state']['lifecycle'],
                         'program_success': score['success'], 'semantic_knowledge_use': 'not_reviewed'}, ensure_ascii=False)
    path = persist_trajectory(runner_name='system-agents', model=model, question=plan['public']['goal'], answer=answer,
        trajectory=serial, directory=directory / 'system-agents' / model_dir_name(model), run_id=plan['run_id'], scenario_id=plan['public']['task_id'], exclusive=True,
        metadata={'protocol': plan['protocol'], 'raw_sha256': sha(case/'raw.json'), 'audit_sha256': sha(audit),
                  'result_sha256': sha(case/'result.json'), 'source_case': str(case.resolve()), 'training_admission': False})
    if path is None:
        raise OSError('upstream trajectory persistence failed')
    return path


def install_offline_scorers(review_path=None):
    review = json.loads(Path(review_path).read_text()) if review_path else {}
    verdicts = {r['run_id']: r for r in review.get('episodes', [])}

    def program(scenario, answer, trajectory_text):
        meta = scenario.evaluation_metadata
        raw = json.loads(Path(meta['raw_path']).read_text())
        if sha(meta['raw_path']) != meta['raw_sha256']:
            raise ValueError('raw evaluation source changed')
        value = score_normal(raw, meta['private_spec'], scoring_version=meta.get('scoring_version'))
        return ScorerResult(scorer='industrial_raw_state', passed=value['success'], score=float(value['success']),
                            rationale='Recomputed from actual saved state and receipts.', details=value)

    def complete(scenario, answer, trajectory_text):
        result = program(scenario, answer, trajectory_text)
        meta = scenario.evaluation_metadata
        verdict = verdicts.get(meta['run_id'], {})
        accepted = (review.get('reviewer_independent') is True and
                    review.get('operation_manifest_sha256') == meta['operation_manifest_sha256'] and
                    verdict.get('accepted') is True and verdict.get('whole_episode_reviewed') is True and
                    verdict.get('audit_sha256') == meta['audit_sha256'] and verdict.get('result_sha256') == meta['result_sha256'])
        return ScorerResult(scorer='industrial_complete', passed=result.passed and accepted,
                            score=float(result.passed and accepted), rationale='Program result plus source-bound saved whole-episode review; missing review is pending.',
                            details={'program_passed': result.passed, 'independent_semantic_review_accepted': accepted})
    register('industrial_raw_state', program)
    register('industrial_complete', complete)


def evaluate_operation(operation, output, *, review_path=None, scoring_version=None):
    operation, output = Path(operation), Path(output)
    manifest = json.loads((operation/'manifest.json').read_text())
    original_scoring = manifest.get('scoring_version')
    effective_scoring = scoring_version or original_scoring
    if review_path and effective_scoring != original_scoring:
        raise ValueError('Saved review requires the original operation scoring version')
    summary = json.loads((operation/'summary.json').read_text())
    cases = {}
    for item in manifest['cases']:
        case = Path(item['path'])
        if sha(case/'plan.json') != item['plan_sha256']:
            raise ValueError('operation task plan changed')
        cases[json.loads((case/'plan.json').read_text())['run_id']] = case
    output.mkdir(parents=True, exist_ok=False)
    scenarios = []
    trajectories = output/'trajectories'
    for record in summary['records']:
        case = cases[record['run_id']]
        plan = json.loads((case/'plan.json').read_text())
        if sha(case/'raw.json') != record['raw_sha256'] or sha(case/'result.json') != record['result_sha256']:
            raise ValueError('closed operation source hashes disagree')
        export_episode(case, plan, trajectories)
        scenarios.append(Scenario(id=plan['public']['task_id'], text=plan['public']['goal'], type='industrial_normal',
            scoring_method='industrial_complete', evaluation_metadata={'run_id': record['run_id'],
            'raw_path': str((case/'raw.json').resolve()), 'raw_sha256': record['raw_sha256'],
            'audit_sha256': sha(case/'system_agent_audit.jsonl'), 'result_sha256': record['result_sha256'],
            'operation_manifest_sha256': sha(operation/'manifest.json'), 'private_spec': plan['private'],
            'scoring_version': effective_scoring}).model_dump())
    scenarios_path = output/'scenarios.json'
    scenarios_path.write_text(json.dumps(scenarios, ensure_ascii=False))
    install_offline_scorers(review_path)
    report = Evaluator(default_scorer='industrial_complete').evaluate(trajectories_path=trajectories, scenarios_paths=[scenarios_path])
    value = report.model_dump(mode='json')
    value['scoring_version'] = effective_scoring
    value['original_scoring_version'] = original_scoring
    value['execution_coverage'] = {'expected': summary['expected_n'], 'attempted': summary['n'],
                                  'unstarted': summary['unstarted_count'], 'full_split_measured': summary['full_split_measured']}
    (output/'report.json').write_text(json.dumps(value, ensure_ascii=False, indent=2))
    return value
