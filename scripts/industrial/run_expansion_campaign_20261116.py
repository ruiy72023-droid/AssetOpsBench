"""Frozen finite expansion from previously unexecuted eligible conditions.

The user's current 14-stage execution instruction authorizes this new scope.
Never reopen old operations, reattempt failed tasks or admit quarantined cases.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'scripts/industrial')]
import run_glm_accounting_only_20261114 as pilot
from split_policy_gate_v2_20261114 import verify_policy

B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
OUT = ROOT / 'artifacts/industrial/execution_20261116/expansion'
DATASET = B / 'scenarios_combined_v2_20261114'
POLICY = B / 'split_scope_review_v2_20261114/policy.json'
CONTROL = Path('/opt/data/private/industrial-persistent/api_spending_control.json')
OP_ID = 'expansion_campaign_20261116'
PRIORITY = [
    ['short_train_14', 'short_train_15', 'short_train_16', 'short_train_17', 'short_train_18'],
    ['short_train_03', 'short_train_04', 'short_train_05', 'short_train_07', 'short_train_11'],
    ['short_train_19', 'short_train_22', 'short_train_23', 'short_train_24', 'short_train_25'],
    ['short_train_26', 'short_train_27', 'diversity_train_09', 'diversity_train_23', 'diversity_train_27'],
    ['diversity_train_01', 'diversity_train_02', 'diversity_train_05', 'diversity_train_06', 'diversity_train_07'],
    ['diversity_train_08', 'diversity_train_11', 'diversity_train_13', 'diversity_train_14', 'diversity_train_15'],
    ['short_train_01', 'diversity_train_19', 'diversity_train_26', 'diversity_train_28', 'diversity_train_30'],
]


def read(p):
    return json.loads(Path(p).read_text())


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write(p, value):
    pilot.write(p, value)


def prior_attempts():
    found = {}
    for folder, children, files in os.walk(B):
        children[:] = [c for c in children if not c.startswith('source_bundle') and c not in {'checkpoint', 'expert_contexts'}]
        if 'started.json' in files and 'plan.json' in files:
            path = Path(folder) / 'plan.json'
            task = read(path).get('public', {}).get('task_id')
            if task:
                found.setdefault(task, []).append(str(path.parent))
    return found


def prepare():
    assert not OUT.exists(), 'Never overwrite a prepared campaign'
    selected = [t for batch in PRIORITY for t in batch]
    verify_policy(POLICY, sha(POLICY), selected)
    history = prior_attempts()
    disposition = B / 'v21_final_candidate_20261115/all60_current_disposition.json'
    records = {r['task_id']: r for r in read(disposition)['records']}
    for tid in selected:
        assert records[tid]['new_v2_eligible'] and not records[tid]['condition_has_admitted_episode']
        assert tid not in history, 'Previously attempted task: ' + tid
    OUT.mkdir(parents=True)
    public = {t['task_id']: t for t in map(json.loads, (DATASET / 'public.jsonl').read_text().splitlines())}
    private = {t['task_id']: t for t in map(json.loads, (DATASET / 'private.jsonl').read_text().splitlines())}
    baseline = B / 'v21_final_candidate_20261115'
    stats = {}
    for name in ['train.jsonl', 'conservative_train_view.jsonl']:
        rows = list(map(json.loads, (baseline / name).read_text().splitlines()))
        stats[name] = {g: {'rows': sum(r['group'] == g for r in rows),
                          'episodes': len({r['episode_id'] for r in rows if r['group'] == g})}
                       for g in sorted({r['group'] for r in rows})}
    write(OUT / 'coverage_start.json', {'baseline': stats, 'all60': list(records.values()),
          'prior_attempts': history, 'reference_counts_are_not_admission_thresholds': True,
          'first_priority_gaps': [
              {'gap': 'second target/parameter mismatch', 'disposition': 'retained; all existing target-mismatch conditions already attempted; no disguised rerun'},
              {'gap': 'query4 exhausted then safe handoff', 'disposition': 'short_train_28 remains quarantined original test mechanism; no new-ID laundering'},
          ]})
    waiver = {'schema': 'current_operation_accounting_only_v1', 'operation_id': OP_ID,
              'operation_root': str(OUT), 'task_ids': selected, 'user_authorized': True,
              'user_instruction_reference': '2026-11-16 current conversation: 请依次执行上面的计划 (all14 stages)',
              'zhipu_fee_gates': False, 'actual_accounting_serial_deduplication_retained': True}
    write(OUT / 'fee_policy.json', waiver)
    template = read(B / 'v21_remaining4_execution_20261115/case_01/plan.json')
    files = pilot.source_hashes()
    for p in [Path(__file__).resolve(), POLICY, Path(read(POLICY)['report']), DATASET / 'manifest.json',
              DATASET / 'public.jsonl', DATASET / 'private.jsonl', disposition, CONTROL,
              baseline / 'data_card.json', baseline / 'row_decisions.jsonl',
              ROOT / 'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml']:
        files[str(p)] = sha(p)
    entries = []
    for batch, tids in enumerate(PRIORITY, 1):
        for ordinal, tid in enumerate(tids, 1):
            directory = OUT / ('batch_%02d' % batch) / tid
            directory.mkdir(parents=True)
            run_id = 'env_expansion_20261116_b%02d_%02d' % (batch, ordinal)
            assert not (Path('/opt/industrial-runtime/runs') / run_id).exists()
            plan = dict(template)
            plan.update(run_id=run_id, public=public[tid], private=private[tid], dataset_path=str(DATASET),
                        dataset_manifest_sha256=sha(DATASET / 'manifest.json'), source_sha256=pilot.source_hashes(),
                        original_control_sha256=sha(CONTROL),
                        task_scope=str(Path('/opt/industrial-runtime/runs') / run_id / 'state.sqlite') + '#task#1',
                        operator_stop_path=str(OUT / 'STOP_REQUESTED.json'),
                        allow_synthetic_workorder_effects=True,
                        authorization=waiver['user_instruction_reference'],
                        scope='One previously unexecuted eligible condition; no automatic data admission.',
                        stop_on_first_error=False, stop_on_first_model_rejection=False,
                        stop_on_provider_error=True, automatic_retry=False)
            write(directory / 'plan.json', plan)
            cfg = read(CONTROL)
            cfg.pop('recovered_scope_policy', None)
            cfg.update(paid_api_enabled=True, allowed_models=['glm-5.3', 'glm-5.3-flash'],
                       max_inflight=1, max_input_bytes=96000, complete_task_envelope_required=False,
                       operation_plan=str(directory / 'plan.json'),
                       operation_fee_waiver={'path': str(OUT / 'fee_policy.json'), 'sha256': sha(OUT / 'fee_policy.json')})
            write(directory / 'pilot_control.json', cfg)
            write(directory / 'authorization.json', {'user_authorized': True, 'plan_sha256': pilot.sha(plan),
                  'expires_unix': time.time() + 7 * 86400, 'instruction_reference': waiver['user_instruction_reference'],
                  'file_sha256': {str(p): sha(p) for p in [directory / 'plan.json', directory / 'pilot_control.json', OUT / 'fee_policy.json']}})
            files[str(directory / 'plan.json')] = sha(directory / 'plan.json')
            files[str(directory / 'pilot_control.json')] = sha(directory / 'pilot_control.json')
            entries.append({'batch': batch, 'task_id': tid, 'directory': str(directory),
                            'group': private[tid]['group'], 'condition': records[tid]['condition'],
                            'plan_sha256': sha(directory / 'plan.json')})
    write(OUT / 'egress_scope.json', {'operation_id': OP_ID, 'authorization': waiver['user_instruction_reference'],
          'task_ids': selected, 'endpoint': 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions',
          'models': ['glm-5.3', 'glm-5.3-flash'], 'attempts_per_task': 1, 'serial': True,
          'maximum_teacher_requests': len(selected) * template['max_calls'],
          'contents': 'Task public goals and permissions, runtime-visible state, bounded approved corpus retrieval, synthetic-user messages and generated in-task history.',
          'excluded_contents': 'Private fixtures/scoring answers, whole corpus/repo, API keys.',
          'review': 'DeepSeek review is a later frozen exact-public-decision scope under the same user plan; no review requests in this teacher operation.'})
    write(OUT / 'manifest.json', {'operation_id': OP_ID, 'status': 'prepared_before_requests',
          'cases': entries, 'files': files, 'batch_count': len(PRIORITY), 'maximum_new_episodes': len(selected),
          'excluded_prior_failures': ['diversity_train_04', 'diversity_train_10', 'diversity_train_24', 'short_train_30'],
          'current_user_supersedes_old_pre_dev_stop': True, 'new_api_calls': 0,
          'runtime_changed': False, 'quarantined_tasks_selected': False})
    return {'prepared': len(entries), 'batches': len(PRIORITY), 'new_api_calls': 0}


def check():
    manifest = read(OUT / 'manifest.json')
    for p, digest in manifest['files'].items():
        assert sha(p) == digest, 'Frozen file changed: ' + p
    verify_policy(POLICY, manifest['files'][str(POLICY)], [c['task_id'] for c in manifest['cases']])
    assert not (OUT / 'OPERATION_CLOSED.json').exists()
    assert not (OUT / 'STOP_REQUESTED.json').exists()
    return manifest


def execute(batch):
    manifest = check()
    reach = OUT / 'offline_readiness.json'
    assert read(reach)['passed'] is True, 'Offline checks required before API'
    directory = OUT / ('batch_%02d' % batch)
    assert directory.is_dir() and not (directory / 'execution_started.json').exists(), 'Batch already attempted or missing'
    if batch > 1:
        previous = OUT / ('batch_%02d' % (batch - 1)) / 'review_and_coverage_closed.json'
        assert previous.is_file(), 'Source review and coverage decision required between batches'
    from industrial_agent.benchmark import read_run, score_run
    from industrial_agent.environment.boundary_interventions import audit_boundary_trace
    from run_v21_remaining4_20261115 import classify
    with (OUT / 'campaign.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check()
        write(directory / 'execution_started.json', {'batch': batch, 'time': time.time(), 'attempt': 1})
        results = []
        try:
            for entry in [c for c in manifest['cases'] if c['batch'] == batch]:
                check()
                case = Path(entry['directory'])
                plan = read(case / 'plan.json')
                assert not (case / 'started.json').exists()
                summary = pilot.execute(case)
                bundle = read_run(plan['run_id'])
                score = score_run(bundle, plan['private'])
                boundary = plan['private'].get('synthetic_boundary_after_approval')
                if boundary:
                    score['checks']['post_boundary_actions'] = audit_boundary_trace(bundle['trace'], boundary['kind'])['passed']
                    score['success'] = all(score['checks'].values())
                result = {'task_id': entry['task_id'], **classify(summary, score)}
                write(case / 'verdict.json', result)
                results.append(result)
                print(json.dumps({'task_id': entry['task_id'], 'classification': result['classification']}, ensure_ascii=False), flush=True)
                if result['stop_reasons']:
                    break
        finally:
            write(directory / 'report.json', {'batch': batch, 'results': results,
                  'not_executed': [c['task_id'] for c in manifest['cases'] if c['batch'] == batch and c['task_id'] not in {r['task_id'] for r in results}],
                  'automatic_retry': False, 'data_accepted': False})
        return {'batch': batch, 'attempted': len(results), 'data_accepted': False}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['prepare', 'check', 'execute'])
    p.add_argument('--batch', type=int)
    args = p.parse_args()
    value = prepare() if args.mode == 'prepare' else {'checked_cases': len(check()['cases'])} if args.mode == 'check' else execute(args.batch)
    print(json.dumps(value, ensure_ascii=False))
