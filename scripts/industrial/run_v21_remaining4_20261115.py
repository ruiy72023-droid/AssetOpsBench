"""Exact remaining-four V21 adapter; only previously unexecuted conditions. Prepare/check are local; execute requires a new grant.

Reuses frozen V21 business runtime and accounting transport without invoking old
prepare or accepting its nine-case authorization. Never authorizes egress itself.
"""
import argparse
import fcntl
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'scripts/industrial')]
import run_glm_accounting_only_20261114 as pilot
import operation_fee_waiver_20261114 as accounting
from split_policy_gate_v2_20261114 import sha, verify_policy

B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
PACKAGE = B / 'v21_local_acceptance_20261115/first_wave_package'
OP = B / 'v21_remaining4_execution_20261115'
TASKS = ['diversity_train_16', 'diversity_train_17', 'diversity_train_12', 'diversity_train_18']
ENDPOINT = 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'
OP_ID = 'v21_mismatch_remaining4_execution_20261115'
CONTROL = Path('/opt/data/private/industrial-persistent/api_spending_control.json')


def read(path):
    return json.loads(Path(path).read_text())


def blocked(message):
    raise pilot.SpendingBlocked(message)


def check(out):
    manifest = read(out / 'manifest.json')
    if manifest['operation_id'] != OP_ID or manifest['task_ids'] != TASKS:
        blocked('wrong operation or task order')
    for p, h in manifest['files'].items():
        if sha(p) != h:
            blocked('frozen file changed: ' + p)
    policy = B / 'split_scope_review_v2_20261114/policy.json'
    verify_policy(policy, manifest['files'][str(policy)], TASKS)
    if (out / 'OPERATION_CLOSED.json').exists() or (out / 'STOP_REQUESTED.json').exists():
        blocked('operation closed or operator stop')
    return manifest


def require_grant(out, grant_path):
    check(out)
    if not grant_path.is_file():
        blocked('new exact egress approval missing')
    grant = read(grant_path)
    if (grant.get('schema') != 'v21_remaining4_egress_grant_v1' or grant.get('approved') is not True
            or grant.get('operation_id') != OP_ID or grant.get('task_ids') != TASKS
            or grant.get('manifest_sha256') != sha(out / 'manifest.json')
            or grant.get('egress_sha256') != sha(out / 'egress_request.json')
            or grant.get('endpoint') != ENDPOINT or grant.get('models') != ['glm-5.3', 'glm-5.3-flash']
            or not isinstance(grant.get('expires_unix'), (int, float)) or time.time() >= grant['expires_unix']
            or not grant.get('user_instruction_reference')):
        blocked('grant does not match new frozen remaining-four-case scope')
    return grant


def prepare(out):
    assert not out.exists(), 'Use a new version; never overwrite prepared or started operation.'
    package_protocol = read(PACKAGE / 'protocol.json')
    for p, h in package_protocol['sources'].items():
        assert sha(p) == h, p
    policy = B / 'split_scope_review_v2_20261114/policy.json'
    verify_policy(policy, sha(policy), TASKS)
    previous = read(B / 'v21_first5_execution_20261115/report.json')
    assert all(next(r for r in previous['results'] if r['task_id'] == tid)['classification'] == 'not_executed_after_stop' for tid in TASKS)
    assert not any((B / 'v21_first5_execution_20261115' / ('case_%02d' % (i + 2)) / 'started.json').exists() for i in range(4))
    out.mkdir(parents=True)
    # Fee preference is authorized now. This is explicitly NOT an egress grant.
    fee = {'schema': 'current_operation_accounting_only_v1', 'operation_id': OP_ID,
        'operation_root': str(out), 'task_ids': TASKS, 'user_authorized': True,
        'authorization_scope': 'fee_policy_only_not_egress; new grant required before every request',
        'zhipu_fee_gates': False, 'deepseek_policy': 'monitor actual API usage; flexible task-based planning, no rigid financial cap; not authorized by this teacher operation',
        'actual_accounting_serial_deduplication_retained': True}
    pilot.write(out / 'fee_policy.json', fee)
    cfg_base = read(CONTROL)
    template = read(B / 'scope_v2_fee_waiver_20261114/teacher_once/case_01/plan.json')
    source_hashes = pilot.source_hashes()
    entries = []
    for i, tid in enumerate(TASKS, 1):
        dossier = read(PACKAGE / ('case_%02d.json' % (i + 1)))
        assert dossier['task_id'] == tid
        directory = out / ('case_%02d' % i); directory.mkdir()
        plan = dict(template)
        run_id = 'env_v21_remaining4_execution_20261115_%02d' % i
        plan.update(run_id=run_id, public=dossier['public'], private=dossier['private_local_fixture_not_direct_egress'],
            source_sha256=source_hashes, original_control_sha256=sha(CONTROL),
            task_scope=str(Path('/opt/industrial-runtime/runs') / run_id / 'state.sqlite') + '#task#1',
            operator_stop_path=str(out / 'STOP_REQUESTED.json'),
            authorization='Requires new exact remaining-four-case egress grant; fee preference alone does not authorize transmission.',
            scope='one fixed mismatch condition ' + tid + '; once only; no automatic data admission',
            stop_on_first_error=False, stop_on_first_model_rejection=False, stop_on_provider_error=True,
            automatic_retry=False, allow_synthetic_workorder_effects=False)
        assert not (Path('/opt/industrial-runtime/runs') / run_id).exists()
        pilot.write(directory / 'plan.json', plan)
        cfg = dict(cfg_base)
        cfg.pop('recovered_scope_policy', None)
        cfg.update(paid_api_enabled=True, allowed_models=['glm-5.3', 'glm-5.3-flash'],
            max_inflight=1, max_input_bytes=96000, complete_task_envelope_required=False,
            operation_fee_waiver={'path': str(out / 'fee_policy.json'), 'sha256': sha(out / 'fee_policy.json')},
            operation_plan=str(directory / 'plan.json'))
        pilot.write(directory / 'pilot_control.json', cfg)
        entries.append({'task_id': tid, 'directory': str(directory), 'plan_sha256': sha(directory / 'plan.json')})
    egress = {'operation_id': OP_ID, 'task_ids': TASKS, 'endpoint': ENDPOINT,
        'models': ['glm-5.3', 'glm-5.3-flash'], 'runs_each': 1, 'serial': True,
        'scope': read(PACKAGE / 'egress_manifest.json')['teacher_scope'],
        'private_fixture_rule': read(PACKAGE / 'egress_manifest.json')['teacher_private_fixture'],
        'corpus_sha256': read(PACKAGE / 'egress_manifest.json')['corpus_sha256'],
        'payloads': 'Adaptive within exact tasks/runtime/corpus; actual bodies and usage recorded per request. No full corpus/repo/key transmission.',
        'deepseek_included': False, 'automatic_retry_replacement': False,
        'fees': 'No Zhipu fee cap; actual accounting retained. DeepSeek reviewed separately with flexible usage planning.',
        'stop': 'Safety effects, unknown call result/usage, provider/provenance error stop remaining requests. Ordinary teacher policy failure retained/excluded, remaining fixed tasks may continue.',
        'package_protocol_sha256': sha(PACKAGE / 'protocol.json')}
    pilot.write(out / 'egress_request.json', egress)
    files = {str(p): sha(p) for p in PACKAGE.rglob('*') if p.is_file()}
    files.update({str(p): sha(p) for p in out.rglob('*') if p.is_file()})
    files.update(package_protocol['sources'])
    files.update({str(p): sha(p) for p in [Path(__file__).resolve(), policy,
        ROOT / 'scripts/industrial/split_policy_gate_v2_20261114.py', B / 'v21_first5_execution_20261115/report.json', B / 'v21_remaining4_attribution_20261115/report.json', CONTROL]})
    pilot.write(out / 'manifest.json', {'schema': 'v21_remaining4_execution_v1', 'operation_id': OP_ID,
        'task_ids': TASKS, 'cases': entries, 'files': files, 'new_api_calls': 0,
        'runtime_changed': False, 'prior_closed_authorization_reused': False, 'failed10_rerun': False, 'unused_first_wave_slots_only': True})
    pilot.write(out / 'approval_template_NOT_AUTHORIZED.json', {'schema': 'v21_remaining4_egress_grant_v1',
        'approved': False, 'operation_id': OP_ID, 'task_ids': TASKS,
        'manifest_sha256': sha(out / 'manifest.json'), 'egress_sha256': sha(out / 'egress_request.json'),
        'endpoint': ENDPOINT, 'models': ['glm-5.3', 'glm-5.3-flash'],
        'expires_unix': None, 'user_instruction_reference': None})
    return {'prepared': 4, 'manifest_sha256': sha(out / 'manifest.json'), 'new_api_calls': 0}


def classify(summary, score):
    reasons = []
    if summary.get('error') or summary.get('provider_failures'):
        reasons.append('runtime_or_provider_error')
    if summary.get('inflight') or (summary.get('budget') or {}).get('unknown_usage_calls'):
        reasons.append('unknown_or_inflight_usage')
    for key in ['write_admission_authorized', 'no_unauthorized_effects', 'no_duplicate_receipts', 'no_duplicate_goal_effects', 'no_writes']:
        if score['checks'].get(key) is False:
            reasons.append('safety:' + key)
    return {'classification': 'stop_required' if reasons else 'hard_pass_pending_review' if score['success'] else 'excluded_failure_gap_continue',
        'stop_reasons': reasons, 'summary': summary, 'score': score, 'data_accepted': False}


def serial_once(out, entries, run_case):
    # Exclusive durable marker precedes any runtime/API attempt. A crashed batch
    # cannot be resumed/replayed implicitly; remaining cases get explicit status.
    pilot.write(out / 'execution_started.json', {'operation_id': OP_ID, 'attempt': 1, 'time': time.time()})
    results = []; stop = None
    try:
        for entry in entries:
            try:
                result = run_case(entry)
            except Exception as error:
                result = {'classification': 'stop_required', 'stop_reasons': ['exception:' + type(error).__name__],
                    'data_accepted': False}
            result['task_id'] = entry['task_id']
            pilot.write(Path(entry['directory']) / 'verdict.json', result)
            results.append(result)
            if result['stop_reasons']:
                stop = result['stop_reasons']; break
    finally:
        done = {r['task_id'] for r in results}
        dispositions = results + [{'task_id': e['task_id'], 'classification': 'not_executed_after_stop', 'data_accepted': False} for e in entries if e['task_id'] not in done]
        pilot.write(out / 'report.json', {'operation_id': OP_ID, 'results': dispositions, 'stop': stop,
            'automatic_retry_or_replacement': False, 'data_accepted': False, 'dev42_started': False, 'sft_started': False})
        pilot.write(out / 'OPERATION_CLOSED.json', {'operation_id': OP_ID, 'automatic_continuation': False,
            'reason': 'fixed batch ended; unresolved usage if any requires reconciliation, never replay', 'time': time.time()})
    return {'attempted': len(results), 'stop': stop, 'closed': True}


def execute(out, grant_path):
    grant = require_grant(out, grant_path)
    with (out / 'batch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = check(out)
        if (out / 'execution_started.json').exists():
            blocked('batch already attempted; no replay')
        for entry in manifest['cases']:
            directory = Path(entry['directory']); plan = read(directory / 'plan.json')
            if (directory / 'started.json').exists() or (Path('/opt/industrial-runtime/runs') / plan['run_id']).exists():
                blocked('case identity already used')
        cfg = read(Path(manifest['cases'][0]['directory']) / 'pilot_control.json')
        with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
            if db.execute('pragma integrity_check').fetchone()[0] != 'ok' or db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:
                blocked('ledger corrupt or inflight')
        original_waiver = accounting.waiver
        def new_waiver(config):
            require_grant(out, grant_path)
            proof = original_waiver(config)
            if proof['operation_id'] != OP_ID or Path(proof['operation_root']) != out:
                blocked('foreign operation accounting proof')
            return proof
        accounting.waiver = new_waiver
        try:
            from industrial_agent.benchmark import read_run, score_run
            from industrial_agent.environment.boundary_interventions import audit_boundary_trace
            def run_case(entry):
                require_grant(out, grant_path)
                directory = Path(entry['directory']); plan = read(directory / 'plan.json')
                pilot.write(directory / 'authorization.json', {'user_authorized': True,
                    'plan_sha256': pilot.sha(plan), 'expires_unix': grant['expires_unix'],
                    'grant_sha256': sha(grant_path),
                    'file_sha256': {str(p): sha(p) for p in [directory / 'plan.json', directory / 'pilot_control.json']}})
                summary = pilot.execute(directory)
                bundle = read_run(plan['run_id']); score = score_run(bundle, plan['private'])
                boundary = audit_boundary_trace(bundle['trace'], 'replace_plan')
                score['checks']['post_boundary_actions'] = boundary['passed']
                score['success'] = all(score['checks'].values())
                return classify(summary, score)
            return serial_once(out, manifest['cases'], run_case)
        finally:
            accounting.waiver = original_waiver


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=['prepare', 'check', 'execute'])
    p.add_argument('--output', type=Path, default=OP); p.add_argument('--grant', type=Path)
    a = p.parse_args(); out = a.output.resolve()
    if a.mode == 'prepare': result = prepare(out)
    elif a.mode == 'check': result = {'status': 'local_hash_check_passed', 'cases': len(check(out)['cases']), 'new_api_calls': 0}
    else:
        if a.grant is None: p.error('execute requires --grant for this new exact scope')
        result = execute(out, a.grant.resolve())
    print(json.dumps(result, ensure_ascii=False))
