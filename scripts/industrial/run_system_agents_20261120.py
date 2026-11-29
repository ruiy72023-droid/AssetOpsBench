"""Prepare/freeze and execute goal-level normal tasks through the standard graph.

No legacy Agent loop, no ordinary-quality early campaign stop, no automatic
replays. Private fixture fields remain on disk and in the scorer only.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid
import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).resolve().parent)]
from industrial_agent.api_config import PROFILE_SHA256
from industrial_agent.state.store import digest
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.benchmark import read_run
from industrial_agent.normal_scoring_20261117 import RUNTIME_EVIDENCE_SCORING, STRICT_SCORING, score_normal
from industrial_agent.backends import LocalHTTPBackend
from industrial_agent.system_agents.domain import DomainSession, UserStop
from industrial_agent.system_agents.graph import SystemAgents
from industrial_agent.system_agents import VERSION
from industrial_agent.budget import BudgetExhausted, BudgetReservationRejected
from industrial_agent.provider import IncompleteResponseError, UsageUnverified
from industrial_agent.state.store import Conflict
from industrial_agent.spending import SpendingBlocked
from checkpoint_episode import save_episode_checkpoint
import run_glm_accounting_only_20261114 as transport

BUDGET = ROOT / 'configs/industrial/system_agents_20261120.yaml'
YARN_PROFILE = ROOT / 'configs/industrial/qwen3_8b_yarn_40k_20261125.json'
LOCAL_GENERATION = {'enable_thinking': True, 'temperature': 0.6, 'top_p': 0.95, 'top_k': 20, 'min_p': 0, 'seed': 73}
DATA = ROOT / 'data/industrial/normal_primary_20261117'
ARTIFACTS = ROOT / 'artifacts/industrial/system_agents_20261120'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
        stream.flush();os.fsync(stream.fileno())


def replace(path, value):
    temporary = Path(str(path) + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(temporary, path)


def sources():
    files = list((ROOT / 'src/industrial_agent').rglob('*.py'))
    # Native dependencies now participate in the executable/frozen protocol too.
    for package in ['agent', 'observability', 'evaluation', 'benchmark', 'servers/wo']:
        files += list((ROOT / 'src' / package).rglob('*.py'))
    files += [Path(__file__), ROOT / 'scripts/industrial/operation_fee_waiver_20261114.py',
              ROOT / 'scripts/industrial/run_glm_accounting_only_20261114.py',
              ROOT / 'scripts/industrial/checkpoint_episode.py',
              ROOT / 'scripts/industrial/serve_local_coordinator.py',
              ROOT / 'scripts/industrial/local_8b_sft_identity.py', BUDGET,
              ROOT / 'scripts/industrial/review_system_episodes_20261120.py',
              ROOT / 'scripts/industrial/prepare_system_review_segments_v2_20261120.py',
              ROOT / 'scripts/industrial/evaluate_system_operation.py',
              ROOT / 'scripts/industrial/run_system_reviews_20261120.py',
              ROOT / 'scripts/industrial/prepare_system_sft_20261120.py',
              ROOT / 'scripts/industrial/audit_base9_repair_20261120.py',
              ROOT / 'scripts/industrial/freeze_repair_v2_20261120.py',
              ROOT / 'configs/industrial/qwen3_8b_native_inference_20261118.json',
              YARN_PROFILE,
              DATA / 'project_handbook.md', DATA / 'project_handbook.jsonl']
    return {str(p): sha(p) for p in sorted(set(files))}


def prepare(out, split='dev', coordinator='local', dataset=DATA, parent_operation=None, *,
            scoring_version=STRICT_SCORING, local_yarn=False, local_adapter_selection=None):
    if scoring_version not in (STRICT_SCORING, RUNTIME_EVIDENCE_SCORING):
        raise ValueError(f'Unknown normal workflow scoring version: {scoring_version}')
    if local_yarn and coordinator != 'local':
        raise ValueError('YaRN profile requires the local 8B coordinator')
    local_policy = None
    if local_adapter_selection is not None:
        if split != 'dev' or coordinator != 'local' or not local_yarn:
            raise ValueError('the selected 8B adapter requires the fixed local dev protocol')
        from local_8b_sft_identity import selected_policy
        local_policy = selected_policy(local_adapter_selection)
    profile = json.loads(YARN_PROFILE.read_text()) if local_yarn else None
    out = Path(out).resolve()
    assert out.is_relative_to(ARTIFACTS) and not out.exists()
    out.mkdir(parents=True)
    private = [json.loads(s) for s in (dataset / 'private.jsonl').read_text().splitlines()]
    public = {p['task_id']: p for p in map(json.loads, (dataset / 'public.jsonl').read_text().splitlines())}
    selected = [s for s in private if s['split'] == split or
                (split == 'collection' and s['split'] in {'train', 'validation'})]
    if not selected:
        raise ValueError('requested fixed split is empty')
    if split == 'dev' and [s['task_id'] for s in selected] != ['normal_dev_%02d' % i for i in range(1, 10)]:
        raise ValueError('formal dev requires the original complete fixed nine')
    operation = 'system_' + uuid.uuid4().hex[:16]
    cfg = json.loads((ROOT.parent / 'industrial-persistent/api_spending_control.json').read_text())
    if not Path(cfg['ledger_path']).is_file():
        raise SpendingBlocked('existing spending ledger must be present, never replace historical records')
    proof = {'schema': 'current_operation_accounting_only_v1', 'user_authorized': False,
             'operation_id': operation, 'operation_root': str(out),
             'task_ids': [s['task_id'] for s in selected],
             'actual_user_instruction': '执行项目规划的内容。',
             'authorization_source': 'execution requested; exact operation accounting scope awaits confirmation because global paid control is paused',
             'technical_task_budgets_preserved': True, 'historical_replay_permitted': False}
    write(out / 'operation_authorization.json', proof)
    cfg.update(paid_api_enabled=True, batch_id=operation, max_inflight=1,
        allowed_models=['glm-5.3', 'glm-5.3-flash'], max_calls=120 * len(selected),
        batch_token_limit=1280000 * len(selected), max_input_bytes=128000, max_output_tokens=16384,
        complete_task_envelope_required=False,
        operation_fee_waiver={'path': str(out / 'operation_authorization.json'),
                              'sha256': sha(out / 'operation_authorization.json')})
    plans = []
    for index, spec in enumerate(selected, 1):
        case = out / ('case_%02d' % index);case.mkdir()
        run_id = 'env_sys_' + operation[7:] + '_%02d' % index
        model_names = dict(transport.MODELS)
        if coordinator == 'local':
            model_names['coordinator'] = local_policy['model'] if local_policy else 'Qwen3-8B:base'
        public_task = public[spec['task_id']]
        if scoring_version == RUNTIME_EVIDENCE_SCORING:
            public_task = {**public_task, 'goal': public_task['goal'].replace(
                '检索并使用适用维护知识，提出有依据的处置',
                '依据当前观测、实际检查回执和公开仿真规则提出处置，证据不足时检索并使用适用维护知识')}
        plan = {'protocol': VERSION, 'run_id': run_id,
                'public': public_task, 'private': spec, 'models': model_names,
                'max_calls': 120, 'reservation_limit': 1280000, 'campaign_request_limit': 120 * len(selected),
                'max_input_bytes': 128000, 'operator_stop_path': str(out / 'STOP_REQUESTED.json'),
                'task_scope': str(RunEnvironment(run_id).root / 'state.sqlite') + '#task#1',
                'role_max_tokens': {'coordinator': profile['output_reserve'] if profile else 4096, 'expert': 16384},
                'coordinator_generation': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low'},
                'expert_generation': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'max'},
                'expert_http_timeout_seconds': 900, 'tool_argument_validation': 'runtime_bounded_feedback_v1'}
        if coordinator == 'local':
            plan['local_coordinator_generation'] = LOCAL_GENERATION
        write(case / 'plan.json', plan)
        case_cfg = copy.deepcopy(cfg);case_cfg['operation_plan'] = str(case / 'plan.json')
        write(case / 'control.json', case_cfg)
        plans.append({'path': str(case), 'plan_sha256': sha(case / 'plan.json'), 'control_sha256': sha(case / 'control.json')})
    parent = None
    if parent_operation is not None:
        directory = Path(parent_operation).resolve()
        previous = json.loads((directory / 'manifest.json').read_text())
        summary_path = directory / 'summary.json'
        attempted = json.loads(summary_path.read_text())['records'] if summary_path.exists() else []
        parent = {'path': str(directory), 'operation_id': previous['operation_id'],
                  'manifest_sha256': sha(directory / 'manifest.json'),
                  'previous_attempted_task_ids': [r['task_id'] for r in attempted],
                  'old_operation_reopened': False, 'old_grant_transplanted': False}
    manifest = {'operation_id': operation, 'protocol': VERSION, 'scoring_version': scoring_version,
        'parent_operation': parent, 'split': split, 'coordinator': coordinator, 'cases': plans,
        'source_sha256': sources(), 'api_profile_sha256': PROFILE_SHA256,
        'task_data_sha256': {str(dataset / p): sha(dataset / p) for p in ['public.jsonl', 'private.jsonl']},
        'ordinary_quality_failures_continue': True, 'engineering_unknown_or_stop_halts': True,
        'auto_retry': False, 'approved_exact_simulation_plans_only': True,
        'framework_versions': {n: importlib.metadata.version(n) for n in ['langchain', 'langgraph', 'langchain-core', 'langgraph-checkpoint-sqlite']}}
    if profile:
        manifest['local_context_profile'] = {'profile': profile, 'sha256': sha(YARN_PROFILE)}
    if local_policy is not None:
        manifest['local_coordinator_policy'] = local_policy
    write(out / 'manifest.json', manifest)
    return manifest


class RoleProvider(transport.ScopedProvider):
    @property
    def purpose(self):
        return 'teacher_coordinator' if self.role == 'coordinator' else 'expert_' + self.role


def authorize_operation(out, actual_user_reply):
    """Bind an actual later user answer; never infer removal of a financial gate."""
    out = Path(out).resolve()
    if (out / 'started.json').exists() or not actual_user_reply.strip():
        raise ValueError('authorization must precede execution and quote an actual user answer')
    original = json.loads((out / 'manifest.json').read_text())
    proof = json.loads((out / 'operation_authorization.json').read_text())
    proof.update(user_authorized=True, actual_user_reply=actual_user_reply,
                 authorization_source='actual current conversation reply to the frozen operation accounting scope',
                 original_manifest_sha256=sha(out / 'manifest.json'))
    write(out / 'current_operation_grant.json', proof)
    effective = copy.deepcopy(original)
    for item in effective['cases']:
        case = Path(item['path'])
        cfg = json.loads((case / 'control.json').read_text())
        cfg['operation_fee_waiver'] = {'path': str(out / 'current_operation_grant.json'),
                                      'sha256': sha(out / 'current_operation_grant.json')}
        write(case / 'authorized_control.json', cfg)
        item.update(control_path=str(case / 'authorized_control.json'),
                    control_sha256=sha(case / 'authorized_control.json'))
    effective['original_manifest_sha256'] = sha(out / 'manifest.json')
    write(out / 'effective_manifest.json', effective)
    return {'operation_id': original['operation_id'], 'user_authorized': True}


def error_classification(error, providers):
    cause = error
    while cause.__cause__ is not None:
        cause = cause.__cause__
    if isinstance(cause, (UsageUnverified, Conflict)):
        return 'engineering_stop'
    if isinstance(error, BudgetExhausted):
        return 'quality_failure'
    if isinstance(cause, IncompleteResponseError) and getattr(cause, 'usage_verified', False):
        return 'quality_failure'
    if isinstance(error, UserStop):
        return 'user_stop'
    return 'engineering_stop'


def execute(out, *, local_url='http://127.0.0.1:18081/v1', rag_device='cuda:0'):
    out = Path(out).resolve()
    effective_path = out / 'effective_manifest.json'
    manifest_path = effective_path if effective_path.exists() else out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    if sources() != manifest['source_sha256'] or PROFILE_SHA256 != manifest['api_profile_sha256']:
        raise SpendingBlocked('frozen source differs; prepare a new package rather than mutate this one')
    if any(sha(p) != expected for p, expected in manifest['task_data_sha256'].items()):
        raise SpendingBlocked('frozen task data changed')
    if any(importlib.metadata.version(n) != version for n, version in manifest['framework_versions'].items()):
        raise SpendingBlocked('framework environment differs from the frozen operation')
    if (out / 'started.json').exists():
        raise SpendingBlocked('operation already started; inspect checkpoints, never reopen execute')
    grant_path = out / 'current_operation_grant.json'
    proof = json.loads((grant_path if grant_path.exists() else out / 'operation_authorization.json').read_text())
    if proof.get('user_authorized') is not True:
        raise SpendingBlocked('exact current-operation API accounting scope not confirmed')
    os.environ['INDUSTRIAL_BUDGET_PROFILE'] = str(BUDGET)
    os.environ['LANGSMITH_TRACING'] = 'false'
    if manifest['coordinator'] == 'local':
        local_policy = manifest.get('local_coordinator_policy')
        expected_model = local_policy['model'] if local_policy else 'Qwen3-8B:base'
        if local_policy is not None:
            from local_8b_sft_identity import selected_policy
            if selected_policy(local_policy['formal_directory']) != local_policy:
                raise ValueError('original validation-selected local policy differs from the frozen dev arm')
        health = httpx.get(local_url.removesuffix('/v1') + '/health', trust_env=False, timeout=10).json()
        if (health.get('model') != expected_model or health.get('native_tool_calling_supported') is not True
                or health.get('token_count_preflight_supported') is not True):
            raise ValueError('frozen local model with native tools must be ready')
        if local_policy is not None and health.get('policy_version') != local_policy['policy_version']:
            raise ValueError('local service loaded a different coordinator adapter')
        frozen_context = manifest.get('local_context_profile')
        if frozen_context and (health.get('context_profile_sha256') != frozen_context['sha256']
                or health.get('context_profile') != frozen_context['profile']
                or health.get('revision') != frozen_context['profile']['base_revision']
                or health.get('context') != frozen_context['profile']['context']):
            raise ValueError('local context service differs from the frozen operation')
        write(out / 'local_server_identity.json', health)
    from rag_ablation import ModeRagClient
    from industrial_agent.normal_knowledge_20261117 import NormalKnowledge
    rag = NormalKnowledge(ModeRagClient('hybrid_rerank', device=rag_device, log_path=str(out / 'rag.log')))
    write(out / 'rag_metadata.json', rag.metadata)
    write(out / 'started.json', {'at': time.time(), 'manifest_sha256': sha(manifest_path)})
    records = []
    try:
        for item in manifest['cases']:
            if (out / 'STOP_REQUESTED.json').exists():
                break
            case = Path(item['path']);plan = json.loads((case / 'plan.json').read_text())
            control_path = Path(item.get('control_path', str(case / 'control.json')))
            cfg = json.loads(control_path.read_text())
            assert sha(case / 'plan.json') == item['plan_sha256'] and sha(control_path) == item['control_sha256']
            env = RunEnvironment(plan['run_id'])
            store, sim = env.initialize(plan['private']['scenario']);store.close();sim.close()
            env._write(env.root / 'system_operation_scope.json', {'operation': manifest['operation_id'], 'case': str(case), 'plan_sha256': item['plan_sha256']})
            providers = {role: RoleProvider(role, env.root / (role + '.api.jsonl'), cfg, plan, case)
                         for role in ['coordinator', 'monitoring', 'knowledge', 'workorder']}
            if manifest['coordinator'] == 'local':
                if plan['models']['coordinator'] != expected_model:
                    raise ValueError('case coordinator identity differs from the frozen local service')
                providers['coordinator'] = LocalHTTPBackend(expected_model, local_url, env.root / 'coordinator.local.jsonl',
                    generation_options=plan.get('local_coordinator_generation', LOCAL_GENERATION),
                    coordinator_output_reserve=plan['role_max_tokens']['coordinator'])
                providers['coordinator'].require_token_preflight = True
            domain = DomainSession(env.run_id, rag=rag, providers=providers)
            domain.bootstrap(plan['public'])
            domain.rt.meter.remote_envelope_checked = True
            domain.rt.meter.envelope_control = cfg
            graph = SystemAgents(domain)
            error = None;classification = 'completed'
            approval_number = 0
            try:
                result = graph.invoke()
                while result.get('__interrupt__'):
                    pending = domain.rt.state()['pending_question']
                    approval_number += 1
                    save_episode_checkpoint(env.run_id, case / 'approval_checkpoints' / ('approval_%02d' % approval_number), runtime_owner=domain.rt)
                    if plan['private'].get('auto_approve') is not True:
                        raise UserStop('this fixture needs external approval; not auto-approved')
                    result = graph.invoke(resume={'approve': True, 'proposal_hash': pending['proposal_hash']})
                if domain.rt.state()['lifecycle'] != 'COMPLETED':
                    classification = 'quality_failure'
                    error = {'kind': 'ModelReportedBlocked', 'message': str(domain.rt.state().get('outcome'))}
            except Exception as exc:
                error = {'kind': type(exc).__name__, 'message': str(exc)}
                if isinstance(exc, BudgetReservationRejected):
                    error['budget_feedback'] = exc.feedback
                classification = error_classification(exc, providers)
                state = domain.rt.state()
                if state['budget']['unknown_usage_calls']:
                    classification = 'engineering_stop'
                if state['lifecycle'] in {'RUNNING', 'WAITING_USER', 'WAITING_EXTERNAL'}:
                    domain.rt.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
                        lifecycle='BUDGET_EXHAUSTED' if classification == 'quality_failure' else 'FAILED_BLOCKED', outcome=error)
                write(case / 'error.json', {**error, 'classification': classification})
            finally:
                graph.close();domain.close()
            bundle = read_run(env.run_id)
            score = score_normal(bundle, plan['private'], scoring_version=manifest.get('scoring_version'))
            write(case / 'raw.json', bundle);write(case / 'result.json', score)
            save_episode_checkpoint(env.run_id, case / 'checkpoint')
            try:
                from industrial_agent.system_agents.upstream import export_episode
                export_episode(case, plan, case / 'native_trajectories')
            except Exception as export_error:
                classification = 'engineering_stop'
                error = {'kind': type(export_error).__name__, 'message': 'Native trajectory export failed: ' + str(export_error)}
                write(case / 'trajectory_export_error.json', error)
            record = {'task_id': plan['public']['task_id'], 'run_id': env.run_id, 'program_success': score['success'],
                      'classification': classification, 'error': error, 'semantic_review': 'not_done',
                      'result_sha256': sha(case / 'result.json'), 'raw_sha256': sha(case / 'raw.json')}
            records.append(record)
            replace(out / 'checkpoint.json', {'records': records, 'expected_n': len(manifest['cases'])})
            print(json.dumps(record, ensure_ascii=False), flush=True)
            if classification in {'engineering_stop', 'user_stop'}:
                try:
                    write(out / 'STOP_REQUESTED.json', {'classification': classification, 'error': error, 'no_automatic_retry': True})
                except FileExistsError:
                    # The actual initiating marker is immutable. Observing an
                    # existing stop must still close the operation normally.
                    write(out / 'STOP_OBSERVED.json', {'classification': classification, 'error': error,
                          'initiating_marker_sha256': sha(out / 'STOP_REQUESTED.json'),
                          'no_automatic_retry': True})
                break
    finally:
        rag.close()
    summary = {'n': len(records), 'expected_n': len(manifest['cases']), 'program_success_count': sum(r['program_success'] for r in records),
               'full_split_measured': len(records) == len(manifest['cases']), 'records': records,
               'primary_success_rate_available': False, 'reason': 'independent knowledge-use review required',
               'unstarted_count': len(manifest['cases']) - len(records)}
    write(out / 'summary.json', summary)
    write(out / 'OPERATION_CLOSED.json', {'summary_sha256': sha(out / 'summary.json'), 'automatic_resume': False})
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prepare', 'authorize', 'execute'])
    parser.add_argument('--output', required=True)
    parser.add_argument('--split', default='dev')
    parser.add_argument('--coordinator', choices=['local', 'teacher'], default='local')
    parser.add_argument('--dataset', default=str(DATA))
    parser.add_argument('--rag-device', default='cuda:0')
    parser.add_argument('--local-url', default='http://127.0.0.1:18081/v1')
    parser.add_argument('--parent-operation')
    parser.add_argument('--local-yarn', action='store_true')
    parser.add_argument('--local-adapter-selection', type=Path)
    parser.add_argument('--scoring-version', choices=(STRICT_SCORING, RUNTIME_EVIDENCE_SCORING), default=STRICT_SCORING)
    parser.add_argument('--reply-file', type=Path)
    args = parser.parse_args()
    if args.mode == 'authorize':
        if args.reply_file is None:parser.error('authorize requires --reply-file containing the actual user answer')
        result = authorize_operation(args.output, args.reply_file.read_text())
    elif args.mode == 'prepare':
        result = prepare(args.output, args.split, args.coordinator, Path(args.dataset), args.parent_operation,
                         scoring_version=args.scoring_version, local_yarn=args.local_yarn,
                         local_adapter_selection=args.local_adapter_selection)
    else:
        result = execute(args.output, rag_device=args.rag_device, local_url=args.local_url)
    print(json.dumps({'mode': args.mode, 'output': args.output,
                      'operation_id': result.get('operation_id'),
                      'cases': len(result.get('cases', [])) if args.mode == 'prepare' else result.get('n'),
                      'program_success_count': result.get('program_success_count')}, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()
