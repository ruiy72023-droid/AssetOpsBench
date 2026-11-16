"""Execution adapter for the previously frozen 17-case protocol.

Preparation is local. Execution additionally requires the final-view readiness
record and an actual grant bound to this independent recipient/data scope.
Never reuse the 35-case expansion grant or admit these runs into training.
"""
import argparse
import fcntl
import json
from pathlib import Path
import sys
import time
import copy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import durable_collection_io_20261116 as durable
import run_expansion_campaign_20261116 as expansion
import run_glm_accounting_only_20261114 as pilot
from run_v21_remaining4_20261115 import classify

ROOT = expansion.ROOT
ORIGINAL = Path('/opt/data/private/AssetOpsBench')
SOURCE = ORIGINAL / 'artifacts/industrial/data_diversity_revision_20261113/v21_uniform17_measurement_package_20261115'
OUT = ORIGINAL / 'artifacts/industrial/execution_20261116/measurement17_revised'
OP_ID = 'uniform17_revised_current_protocol_20261116'
read, sha = expansion.read, expansion.sha
write = durable.DurableWriter(OUT,Path('/opt/industrial-runtime/durable-api-spool/measurement17_revised_20261116'))
pilot.write = write


def verify_source():
    manifest = read(SOURCE / 'manifest.json')
    for path, digest in manifest['files'].items():
        if sha(path) != digest:
            raise ValueError('Original 17-case package no longer applicable: ' + path)
    protocol = read(SOURCE / 'protocol.json')
    if len(protocol['cases']) != 17 or not protocol['no_requirement_all17_quality_success']:
        raise ValueError('Invalid fixed measurement contract')
    current = pilot.source_hashes()
    for item in protocol['cases']:
        plan = read(item['plan'])
        before = {str(Path(k).relative_to(ORIGINAL)):v for k,v in plan['source_sha256'].items()}
        after = {str(Path(k).relative_to(ROOT)):v for k,v in current.items()}
        changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
        assert changed == {'src/industrial_agent/runtime.py','src/industrial_agent/workorder_delegation.py','src/industrial_agent/coordinator_revision_guidance_20261116.py'}, changed
    return protocol


def prepare():
    assert not OUT.exists(), 'Never overwrite a prepared measurement'
    protocol = verify_source()
    OUT.mkdir()
    fee = {'schema': 'current_operation_accounting_only_v1', 'operation_id': OP_ID,
           'operation_root': str(OUT), 'task_ids': [c['task_id'] for c in protocol['cases']],
           'user_authorized': True, 'authorization_scope': 'existing fee preference only; online data-scope grant separately required'}
    write(OUT / 'fee_policy.json', fee)
    files = {str(SOURCE / 'manifest.json'): sha(SOURCE / 'manifest.json'),
             str(SOURCE / 'protocol.json'): sha(SOURCE / 'protocol.json'),
             str(Path(__file__).resolve()): sha(__file__)}
    files.update(read(SOURCE / 'manifest.json')['files'])
    cases = []
    allowed_deltas = {'operator_stop_path','authorization','scope','source_sha256','run_id','task_scope'}
    for item in protocol['cases']:
        directory = OUT / ('case_%02d' % item['ordinal'])
        directory.mkdir()
        original = read(item['plan'])
        plan = copy.deepcopy(original)
        run_id = 'env_uniform17_revision_20261116_%02d' % item['ordinal']
        plan.update(source_sha256=pilot.source_hashes(),run_id=run_id,task_scope='/opt/industrial-runtime/runs/'+run_id+'/state.sqlite#task#1')
        plan.update(operator_stop_path=str(OUT / 'STOP_REQUESTED.json'),
                    authorization='Current 14-stage plan; separate actual data-scope grant required by this adapter.',
                    scope='Fixed current-protocol measurement only, once; no training-data admission.')
        assert {k for k in plan if plan[k] != original[k]} <= allowed_deltas
        assert not (Path('/opt/industrial-runtime/runs') / plan['run_id']).exists()
        write(directory / 'plan.json', plan)
        cfg = read(expansion.CONTROL)
        cfg.pop('recovered_scope_policy', None)
        cfg.update(paid_api_enabled=True, allowed_models=['glm-5.3', 'glm-5.3-flash'],
                   max_inflight=1, max_input_bytes=96000, complete_task_envelope_required=False,
                   operation_plan=str(directory / 'plan.json'),
                   operation_fee_waiver={'path': str(OUT / 'fee_policy.json'), 'sha256': sha(OUT / 'fee_policy.json')})
        write(directory / 'pilot_control.json', cfg)
        auth = {'user_authorized': True, 'plan_sha256': pilot.sha(plan), 'expires_unix': time.time() + 7*86400,
                'instruction_reference': 'Only usable through this adapter after its actual scope grant check.',
                'file_sha256': {str(p): sha(p) for p in [directory / 'plan.json', directory / 'pilot_control.json', OUT / 'fee_policy.json']}}
        write(directory / 'authorization.json', auth)
        for p in [directory / 'plan.json', directory / 'pilot_control.json', directory / 'authorization.json']:
            files[str(p)] = sha(p)
        cases.append({**item, 'directory': str(directory), 'adapted_plan_sha256': sha(directory / 'plan.json')})
    scope = read(SOURCE / 'egress_scope_NOT_AUTHORIZED.json')
    scope.update(operation_id=OP_ID, original_scope_sha256=sha(SOURCE / 'egress_scope_NOT_AUTHORIZED.json'))
    write(OUT / 'egress_scope_NOT_AUTHORIZED.json', scope)
    for p in [OUT / 'fee_policy.json', OUT / 'egress_scope_NOT_AUTHORIZED.json']:
        files[str(p)] = sha(p)
    write(OUT / 'manifest.json', {'operation_id': OP_ID, 'cases': cases, 'files': files,
          'protocol_sha256': sha(SOURCE / 'protocol.json'), 'source_revision_explicitly_bound':True, 'fixture_models_budget_scoring_unchanged':True,
          'training_data_admission': False, 'requests_sent': 0})
    write(OUT / 'revision_applicability.json', {'source_runtime':str(ROOT),'changed_sources':['runtime.py','workorder_delegation.py','coordinator_revision_guidance_20261116.py'],'public_private_models_budget_unchanged':True,'old_results_not_reused_as_current_measurement':True,'offline_tests_pending':True,'requests_sent':0})
    return {'prepared_cases': len(cases), 'requests_sent': 0, 'execution_authorized': False}


def check():
    manifest = read(OUT / 'manifest.json')
    for path, digest in manifest['files'].items():
        assert sha(path) == digest, path
    assert not (OUT / 'OPERATION_CLOSED.json').exists() and not (OUT / 'STOP_REQUESTED.json').exists()
    return manifest


def grant_check(path):
    manifest = check()
    grant = read(path)
    scope = read(OUT / 'egress_scope_NOT_AUTHORIZED.json')
    expected = {'approved': True, 'operation_id': OP_ID, 'manifest_sha256': sha(OUT / 'manifest.json'),
                'scope_sha256': sha(OUT / 'egress_scope_NOT_AUTHORIZED.json'),
                'endpoint': scope['endpoint'], 'models': scope['models']}
    if any(grant.get(k) != v for k, v in expected.items()) or not grant.get('explicit_user_reply'):
        raise ValueError('Actual independent 17-case egress grant required; expansion grant is insufficient')
    if type(grant.get('expires_unix')) not in {int, float} or time.time() >= grant['expires_unix']:
        raise ValueError('Measurement grant expired')
    ready = read(OUT / 'offline_readiness.json')
    assert ready['passed'] and ready['manifest_sha256'] == sha(OUT / 'manifest.json')
    data_ready = read(Path(grant['final_view_readiness']))
    assert sha(grant['final_view_readiness']) == grant['final_view_readiness_sha256']
    assert data_ready['exact_final_file_technical_checks_passed'] is True
    return manifest


def execute(path):
    manifest = grant_check(path)
    from industrial_agent.benchmark import read_run, score_run
    from industrial_agent.environment.boundary_interventions import audit_boundary_trace
    assert not (OUT / 'execution_started.json').exists(), 'Once-only measurement already attempted'
    results = []
    with (OUT / 'measurement.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write(OUT / 'execution_started.json', {'grant_sha256': sha(path), 'time': time.time()})
        try:
            for item in manifest['cases']:
                grant_check(path)
                directory = Path(item['directory'])
                plan = read(directory / 'plan.json')
                try:
                    summary = pilot.execute(directory)
                    run = read_run(plan['run_id'])
                    score = score_run(run, plan['private'])
                    boundary = plan['private'].get('synthetic_boundary_after_approval')
                    if boundary:
                        score['checks']['post_boundary_actions'] = audit_boundary_trace(run['trace'], boundary['kind'])['passed']
                        score['success'] = all(score['checks'].values())
                    result = {'task_id': item['task_id'], **classify(summary, score)}
                except Exception as error:
                    result = {'task_id': item['task_id'], 'classification': 'stop_required',
                              'stop_reasons': ['exception:' + type(error).__name__],
                              'error': {'kind': type(error).__name__, 'message': str(error)[:300]},
                              'score': {'success': False, 'checks': {}},
                              'actual_usage_requires_reconciliation': True, 'data_accepted': False}
                write(directory / 'verdict.json', result)
                results.append(result)
                print(json.dumps({'task_id': item['task_id'], 'classification': result['classification']}, ensure_ascii=False), flush=True)
                if result['stop_reasons']:
                    break
        finally:
            write(OUT / 'report.json', {'operation_id': OP_ID, 'fixed_case_count': 17,
                  'attempted_cases': len(results), 'all17_have_actual_dispositions': len(results) == 17,
                  'results': results, 'quality_failures_retained_in_denominator': True,
                  'quality_successes': sum(r['score']['success'] for r in results),
                  'not_executed': [c['task_id'] for c in manifest['cases'] if c['task_id'] not in {r['task_id'] for r in results}],
                  'training_data_admission': False, 'automatic_retry': False})
            write(OUT / 'OPERATION_CLOSED.json', {'time': time.time(), 'automatic_continuation': False})
    return {'attempted_cases': len(results), 'fixed_case_count': 17}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['prepare', 'check', 'execute'])
    p.add_argument('--grant', type=Path)
    args = p.parse_args()
    if args.mode == 'prepare':
        result = prepare()
    elif args.mode == 'check':
        result = {'verified_cases': len(check()['cases']), 'requests_sent': 0}
    else:
        if args.grant is None:
            p.error('execute requires actual exact-scope grant')
        result = execute(args.grant)
    print(json.dumps(result, ensure_ascii=False), flush=True)
