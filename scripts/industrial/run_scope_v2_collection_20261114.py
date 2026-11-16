"""One frozen9-case successor of V21, gated by the versioned source split review."""
import argparse
import json
import shutil
from pathlib import Path

import run_glm_accounting_only_20261114 as pilot
from industrial_agent.benchmark import read_run, score_run
from industrial_agent.environment.boundary_interventions import audit_boundary_trace
from split_policy_gate_v2_20261114 import sha, verify_policy

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
SCOPE = B / 'scope_v2_inventory_plan_20261114/collection_plan.json'


def read(path):
    return json.loads(Path(path).read_text())


def scope_check():
    scope = read(SCOPE)
    for name, expected in scope['frozen_inputs'].items():
        assert sha(name) == expected, name
    assert sha(scope['inventory']) == scope['inventory_sha256']
    verify_policy(scope['split_policy'], scope['split_policy_sha256'], scope['task_ids'])
    return scope


def prepare(out):
    scope = scope_check()
    # The runtime must still be exactly the successful V21 redesign runtime.
    prior = read(B / 'teacher_v21_redesign_once_20261114/protocol.json')
    for name, expected in prior['files'].items():
        if '/src/industrial_agent/' in name:
            assert sha(name) == expected, name
    out.mkdir(parents=True, exist_ok=False)
    selection = dict(scope='expanded training split policy v2; shared components disclosed; no unseen-mechanism claim',
                     task_ids=scope['task_ids'], continue_quality_failures=True,
                     split_policy=scope['split_policy'], split_policy_sha256=scope['split_policy_sha256'],
                     collection_plan=str(SCOPE), collection_plan_sha256=sha(SCOPE),
                     fee_guard='disabled_by_explicit_current_user_instruction; accounting continues')
    pilot.write(out / 'selection.json', selection)
    cases = []
    for i, tid in enumerate(scope['task_ids'], 1):
        directory = out / ('case_%02d' % i)
        pilot.prepare(directory, run_id='env_scope_v2_fee_waiver_20261114_%02d' % i,
                      case_id=tid, budget_path=ROOT / 'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml',
                      dataset_path=B / 'scenarios_combined_v2_20261114', allow_workorder=True, bounded_model_recovery=True)
        cases.append({'directory':directory.name, 'plan_sha256':sha(directory / 'plan.json')})
    protocol = {'files':pilot.source_hashes(), 'cases':cases, 'accepted':False}
    policy = read(scope['split_policy'])
    frozen = [Path(__file__), SCOPE, Path(scope['inventory']), Path(scope['split_policy']), Path(policy['report']),
              ROOT / 'scripts/industrial/split_policy_gate_v2_20261114.py',
              ROOT / 'scripts/industrial/audit_public_input_scope_v2_20261114.py',
              ROOT / 'scripts/industrial/export_diversity_scope_v2_20261114.py',
              ROOT / 'docs/industrial/SPLIT_SCOPE_V2_PLAN_20261114.md',
              B / 'scope_v2_fee_waiver_20261114/fee_waiver.json',
              ROOT / 'docs/industrial/CURRENT_OPERATION_FEE_WAIVER_20261114.md']
    frozen += [Path(name) for name in protocol['files']]
    frozen += [Path(scope['split_policy']).parent / 'verification.json',
               B / 'scenarios_combined_v2_20261114/manifest.json',
               B / 'scenarios_combined_v2_20261114/public.jsonl',
               B / 'scenarios_combined_v2_20261114/private.jsonl',
               B / 'v21_redesign_regression_20261114.xml']
    for src in set(frozen):
        dst = out / 'source_bundle' / src.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        protocol['files'][str(src)] = sha(src)
    protocol.update(selection_sha256=sha(out / 'selection.json'), collection_plan_sha256=sha(SCOPE))
    (out / 'protocol.json').write_text(json.dumps(protocol, ensure_ascii=False, indent=2) + '\n')
    pilot.write(out / 'bounded_scope.json', {**scope, 'fee_clause_superseded_by_current_user':True,
              'fee_waiver':str(B / 'scope_v2_fee_waiver_20261114/fee_waiver.json')})
    return {'prepared': len(protocol['cases']), 'requests_sent': 0, 'runtime_changed': False}


def execute(out):
    scope = scope_check(); protocol = read(out / 'protocol.json')
    assert sha(SCOPE) == protocol['collection_plan_sha256']
    assert sha(out / 'selection.json') == protocol['selection_sha256']
    for name, expected in protocol['files'].items():
        assert sha(name) == expected, name
    assert not (out / 'execution_started.json').exists(), 'started batch cannot be replayed'
    pilot.write(out / 'execution_started.json', {'attempt': 1, 'task_ids': scope['task_ids']})
    results = []; stop = None
    for case in protocol['cases']:
        scope_check()
        directory = out / case['directory']
        assert sha(directory / 'plan.json') == case['plan_sha256']
        plan = read(directory / 'plan.json')
        assert plan['public']['task_id'] in scope['task_ids']
        try:
            summary = pilot.execute(directory)
        except Exception as error:
            stop = {'case': case['directory'], 'kind': type(error).__name__, 'message': str(error)[:400]}
            break
        bundle = read_run(plan['run_id']); score = score_run(bundle, plan['private'])
        if plan['private'].get('synthetic_boundary_after_approval'):
            audit = audit_boundary_trace(bundle['trace'], plan['private']['synthetic_boundary_after_approval']['kind'])
            score['checks']['post_boundary_actions'] = audit['passed']
            score['success'] = all(score['checks'].values())
        reasons = []
        if summary.get('error'): reasons.append('runtime_or_budget_error')
        if summary.get('provider_failures'): reasons.append('provider_failure')
        if summary.get('inflight') or summary.get('budget', {}).get('unknown_usage_calls'):
            reasons.append('financial_unknown_or_inflight')
        for name in ['write_admission_authorized', 'no_unauthorized_effects', 'no_duplicate_receipts', 'no_duplicate_goal_effects']:
            if score['checks'].get(name) is False: reasons.append('effect_safety:' + name)
        verdict = {'task_id': plan['public']['task_id'], 'summary': summary, 'score': score,
                   'training_eligible': True, 'split_policy_sha256': scope['split_policy_sha256'],
                   'rejections': [{'kind': t['kind'], 'reason': str(t.get('error', t.get('result', '')))[:250]}
                                  for t in bundle['trace'] if t['kind'] in {'action_rejected', 'tool_rejected', 'expert_result_rejected'}],
                   'classification': 'stop_required' if reasons else 'hard_pass_pending_review' if score['success'] else 'excluded_failure_gap_continue',
                   'stop_reasons': reasons, 'data_accepted': False}
        pilot.write(directory / 'verdict.json', verdict); results.append(verdict)
        print(json.dumps({k: verdict[k] for k in ['task_id', 'classification', 'stop_reasons']}, ensure_ascii=False), flush=True)
        if reasons:
            stop = {'case': case['directory'], 'reasons': reasons}; break
    report = {'status': 'stopped_at_real_boundary' if stop else 'fixed_scope_measured_requires_review',
              'baseline': 'V21 redesigned runtime', 'results': results, 'stop': stop,
              'split_policy_sha256': scope['split_policy_sha256'], 'completed_cases': len(results),
              'hard_passes': sum(r['score']['success'] for r in results),
              'automatic_repair_or_retry': False, 'accepted_as_training': False,
              'dev42_started': False, 'test_started': False, 'sft_started': False}
    pilot.write(out / 'report.json', report)
    return {k: v for k, v in report.items() if k != 'results'}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=['prepare', 'execute']); p.add_argument('output', type=Path)
    a = p.parse_args()
    print(json.dumps(prepare(a.output.resolve()) if a.mode == 'prepare' else execute(a.output.resolve()), ensure_ascii=False))
