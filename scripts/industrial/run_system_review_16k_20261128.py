"""Freeze and execute the 16K low-thinking continuation of the teacher review."""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

import run_system_reviews_20261120 as legacy
from run_system_reviews_20261120 import (
    ENDPOINT, PROFILE_SHA256, ROOT, accounting, authorize, check, credential, endpoint_for_model,
    input_bytes, post, read, read_usage, sha, validate, value_sha, write,
)
import continue_system_reviews_20261127 as continuation

OUTPUT_LIMIT = 16384


def freeze(source, out):
    source, out = Path(source).resolve(), Path(out).resolve()
    record = read(source)
    if out.exists() or not record['cases'] or record['egress_authorized'] or record['requests_sent']:
        raise ValueError('need new output and unexecuted exact review bodies')
    for path, expected in record['source_files'].items():
        if sha(path) != expected:
            raise ValueError('source package changed')
    if record['model'] != 'deepseek-flash' or record['endpoint'] != ENDPOINT:
        raise ValueError('independent review recipient changed')
    for case in record['cases']:
        if (case['input_bytes'] > 128000 or case['input_bytes'] != input_bytes(case['body']['messages'], case['body'])
                or case['body_sha256'] != value_sha(case['body']) or case['body']['max_tokens'] != OUTPUT_LIMIT):
            raise ValueError('invalid exact review sizing or body')
    out.mkdir(parents=True)
    operation_id = 'system_review_' + uuid.uuid4().hex[:16]
    plan = {'schema': 'system_whole_episode_execution_v2', 'operation_id': operation_id,
            'cases': record['cases'], 'episodes': record['episodes'],
            'operation_manifest_sha256': record['operation_manifest_sha256'],
            'source_plan': str(source), 'source_plan_sha256': sha(source),
            'automatic_retry': False, 'accepted_for_training': False}
    if 'program_scoring' in record:
        plan['program_scoring'] = record['program_scoring']
    write(out / 'plan.json', plan)
    proof = {'schema': 'current_operation_accounting_only_v1', 'user_authorized': False,
             'operation_id': operation_id, 'operation_root': str(out),
             'task_ids': [r['task_id'] for r in record['episodes']],
             'scope': 'fixed independent whole-public-episode bodies once, no automatic retries'}
    write(out / 'pending_grant.json', proof)
    cfg = read(ROOT.parent / 'industrial-persistent/api_spending_control.json')
    cfg.update(paid_api_enabled=True, batch_id=operation_id, allowed_models=['deepseek-flash'],
               max_input_bytes=128000, max_output_tokens=OUTPUT_LIMIT, max_inflight=1,
               complete_task_envelope_required=False, operation_plan=str(out / 'plan.json'))
    write(out / 'pending_control.json', cfg)
    files = dict(record['source_files']);files[str(source)] = sha(source)
    for path in [Path(__file__).resolve(), Path(legacy.__file__).resolve(), Path(accounting.__file__).resolve(),
                 ROOT / 'src/industrial_agent/deepseek_transport.py',
                 ROOT / 'src/industrial_agent/provider.py', ROOT / 'src/industrial_agent/spending.py',
                 ROOT / 'src/industrial_agent/api_config.py',
                 ROOT / 'scripts/industrial/review_diversity_semantics_v3_20261114.py',
                 out / 'plan.json', out / 'pending_grant.json', out / 'pending_control.json']:
        files[str(path)] = sha(path)
    manifest = {'operation_id': operation_id, 'source_sha256': files,
                'api_profile_sha256': PROFILE_SHA256, 'model': 'deepseek-flash', 'endpoint': ENDPOINT,
                'calls': len(plan['cases']), 'sum_input_bytes': sum(c['input_bytes'] for c in plan['cases']),
                'max_output_tokens_each': OUTPUT_LIMIT,
                'sum_reserved_output_tokens': len(plan['cases']) * OUTPUT_LIMIT, 'requests_sent': 0}
    write(out / 'manifest.json', manifest)
    return {k: manifest[k] for k in ['operation_id', 'calls', 'sum_input_bytes', 'requests_sent']}


def execute(out):
    out = Path(out).resolve();manifest, plan = check(out)
    grant = read(out / 'current_review_grant.json')
    cfg = read(out / 'authorized_control.json')
    output_limit = manifest['max_output_tokens_each']
    if (output_limit != OUTPUT_LIMIT or cfg['max_output_tokens'] != output_limit
            or manifest['calls'] != len(plan['cases'])):
        raise ValueError('review output cap or request count differs from frozen settings')
    if (grant.get('user_authorized') is not True or grant.get('manifest_sha256') != sha(out / 'manifest.json')
            or grant.get('calls') != len(plan['cases']) or grant.get('endpoint') != ENDPOINT
            or sha(out / 'authorized_control.json') != read(out / 'authorized_control_identity.json')['sha256']):
        raise PermissionError('actual independent review grant does not bind the frozen bodies')
    if (out / 'OPERATION_CLOSED.json').exists() or (out / 'STOP_REQUESTED.json').exists():
        raise PermissionError('closed/stopped review never automatically reopens')
    if endpoint_for_model('deepseek-flash') != ENDPOINT:
        raise ValueError('independent review endpoint changed')
    key = credential('deepseek-flash')
    import httpx
    results, stop = [], None
    with (out / 'review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write(out / 'execution_started.json', {'at': time.time(), 'grant_sha256': sha(out / 'current_review_grant.json')})
        try:
            for case in plan['cases']:
                if (out / 'STOP_REQUESTED.json').exists():
                    raise RuntimeError('user review stop')
                request = case['body']
                if request['max_tokens'] != output_limit or value_sha(request) != case['body_sha256']:
                    raise ValueError('prepared exact body changed')
                reservation = accounting.reserve(cfg, 'deepseek-flash', case['input_bytes'], output_limit,
                    request['messages'], request, purpose='source_bound_semantic_review_20261114',
                    request_scope=str(out / 'review.api.jsonl'),
                    probe={'plan_sha256': value_sha(plan), 'case_id': case['case_id']})
                with (out / 'review.api.jsonl').open('a') as stream:
                    stream.write(json.dumps({'case_id': case['case_id'], 'reservation_id': reservation['id'], 'body_sha256': case['body_sha256']}) + '\n')
                    stream.flush();os.fsync(stream.fileno())
                status, usage, failure, judgment, financial_error = None, None, None, None, None
                try:
                    if endpoint_for_model('deepseek-flash') != ENDPOINT:
                        raise ValueError('independent review endpoint changed')
                    with httpx.Client(timeout=300, trust_env=False, transport=httpx.HTTPTransport(retries=0), follow_redirects=False) as client:
                        response = post(client, ENDPOINT, key, request, 300)
                    status = response.status_code;raw = response.content
                    write(out / (reservation['id'] + '_response.json'), {
                        'case_id': case['case_id'], 'http_status': status,
                        'raw_response_b64': base64.b64encode(raw).decode(),
                        'raw_response_sha256': hashlib.sha256(raw).hexdigest(), 'body_sha256': case['body_sha256']})
                    data = response.json();usage = read_usage(data) if status == 200 else None
                    if status != 200 or usage is None or data.get('model') != 'deepseek-flash' or usage['completion_tokens'] > output_limit:
                        financial_error = 'http_identity_usage_or_cap';raise ValueError(financial_error)
                    choice = data['choices'][0]
                    if choice['finish_reason'] != 'stop':
                        raise ValueError('incomplete review: ' + str(choice['finish_reason']))
                    judgment = validate(choice['message'], case['rows'])
                except Exception as error:
                    failure = {'kind': type(error).__name__, 'message': str(error)}
                    if usage is None:
                        financial_error = financial_error or 'unknown_usage'
                finally:
                    settled = accounting.settle(reservation, usage, status, failure_reason=financial_error)
                calibrated = not case['expected_calibration'] or judgment is not None and judgment['rows'][0]['verdict'] == case['expected_calibration']
                result = {'case_id': case['case_id'], 'rows': case['rows'], 'judgment': judgment,
                          'transport_and_format_passed': failure is None, 'calibration_passed': calibrated,
                          'error': failure, 'reservation_id': reservation['id'], 'usage': usage,
                          'settlement_halt': settled.get('halt_reason'), 'data_accepted': False}
                write(out / (case['case_id'] + '.json'), result);results.append(result)
                print(json.dumps({'case': case['case_id'], 'transport_and_format_passed': failure is None, 'calibration_passed': calibrated}), flush=True)
                if failure or not calibrated or settled.get('halt_reason'):
                    stop = case['case_id'];break
        except Exception as error:
            stop = {'kind': type(error).__name__, 'message': str(error)}
            raise
        finally:
            write(out / 'report.json', {'operation_id': manifest['operation_id'], 'results': results,
                                      'stop': stop, 'accepted_for_training': False, 'automatic_retry': False})
            write(out / 'OPERATION_CLOSED.json', {'at': time.time(), 'automatic_continuation': False})
    return {'completed': len(results), 'expected': len(plan['cases']), 'stop': stop}


def prepare_continuation(previous: Path, source: Path, output: Path):
    previous, source, output = (path.resolve() for path in (previous, source, output))
    manifest, plan, reviewed, failures, receipts = continuation.verified_cases(previous)
    if (manifest['operation_id'] != continuation.ORIGINAL_OPERATION
            or sorted(reviewed) != [-3, -2, -1, 0, 1]
            or len(failures) != 1 or failures[0]['rows'] != [2]):
        raise ValueError('unexpected source review state for this continuation')
    original_plan_path = Path(plan['source_plan'])
    actor = original_plan_path.parent.parent
    if source.parent != actor or output.parent != actor or source.exists() or output.exists():
        raise ValueError('use fresh review directories under the original actor operation')
    if sha(original_plan_path) != plan['source_plan_sha256']:
        raise ValueError('original review source plan changed')
    original = read(original_plan_path)
    work = []
    for case in plan['cases']:
        row, = case['rows']
        if row in reviewed:
            continue
        original_body = case['body']
        if (original_body['max_tokens'] != 8192 or original_body['thinking'] != {'type': 'enabled'}
                or original_body['reasoning_effort'] != 'low'):
            raise ValueError('unexpected source request configuration')
        body = {**original_body, 'max_tokens': OUTPUT_LIMIT}
        work.append({**case, 'body': body, 'body_sha256': value_sha(body),
                     'input_bytes': input_bytes(body['messages'], body)})

    expected_rows = {row for episode in plan['episodes'] for row in episode['rows_0based']}
    outstanding = {case['rows'][0] for case in work}
    if (expected_rows != outstanding | {0, 1} or len(work) != len(outstanding)
            or len({case['body_sha256'] for case in work}) != len(work)):
        raise ValueError('continuation source coverage or request identity mismatch')

    source.mkdir()
    coverage_path = source / 'continuation_coverage.json'
    write(coverage_path, {'original_review_path': str(previous), 'original_review_id': manifest['operation_id'],
                          'original_report_sha256': sha(previous / 'report.json'),
                          'reused_original_rows': [0, 1], 'reused_calibration_rows': [-3, -2, -1],
                          'new_rows_by_original_row': {str(row): [row] for row in sorted(outstanding)},
                          'source_page_partition_preserved': True, 'thinking': 'enabled',
                          'reasoning_effort': 'low', 'max_output_tokens_each': OUTPUT_LIMIT})
    files = {**original['source_files'], **manifest['source_sha256'], **receipts}
    for path in (Path(continuation.__file__).resolve(), coverage_path, previous / 'manifest.json',
                 previous / 'report.json', previous / 'OPERATION_CLOSED.json', previous / 'current_review_grant.json',
                 previous / 'authorized_control.json', previous / 'execution_started.json',
                 *previous.glob('*_response.json')):
        files[str(path)] = sha(path)
    pending_path = source / 'review_plan_NOT_AUTHORIZED.json'
    write(pending_path, {**original, 'schema': 'teacher_review_continuation_low_thinking_16k_20261128',
                         'cases': work, 'source_files': files, 'continued_from': manifest['operation_id'],
                         'max_output_tokens_each': OUTPUT_LIMIT,
                         'sum_input_bytes': sum(case['input_bytes'] for case in work)})
    return freeze(pending_path, output)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='mode', required=True)
    prepare = commands.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        prepare.add_argument(name, type=Path)
    start = commands.add_parser('execute')
    start.add_argument('output', type=Path)
    start.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    if args.mode == 'prepare':
        result = prepare_continuation(args.previous, args.source, args.output)
    else:
        auth = authorize(args.output, args.reply_file.read_text())
        print(json.dumps(auth, ensure_ascii=False), flush=True)
        result = execute(args.output)
        if result['stop'] is None and result['completed'] == result['expected']:
            result['review'] = continuation.finalize(args.output)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
