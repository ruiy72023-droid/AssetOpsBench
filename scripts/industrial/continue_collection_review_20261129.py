"""Continue the closed collection review with one larger request and exact receipt reuse."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

import continue_system_reviews_20261127 as continuation
import run_system_reviews_20261120 as review


ORIGINAL = 'system_review_8a5c7aa9a12a4b64'
PROBE_CASE = 'page_111_part_05'
BASE_CAP = 16384
PROBE_CAP = 32768


def reviewed_rows(plan):
    rows = [row for episode in plan['episodes'] for row in episode['rows_0based']]
    if len(set(rows)) != len(rows):
        raise ValueError('episode review rows overlap')
    return set(rows)


def verify_work(cases, manifest=None):
    ids, digests, caps = set(), set(), Counter()
    for index, case in enumerate(cases):
        limit = PROBE_CAP if index == 0 else BASE_CAP
        body = case['body']
        if ((case['case_id'] == PROBE_CASE) != (index == 0) or len(case['rows']) != 1
                or body['max_tokens'] != limit or body['model'] != 'deepseek-flash'
                or body['thinking'] != {'type': 'enabled'} or body['reasoning_effort'] != 'low'
                or review.value_sha(body) != case['body_sha256']
                or review.input_bytes(body['messages'], body) != case['input_bytes']
                or case['input_bytes'] > 128000 or case['case_id'] in ids or case['body_sha256'] in digests):
            raise ValueError('request body, thinking mode, cap, or order differs from the continuation')
        ids.add(case['case_id'])
        digests.add(case['body_sha256'])
        caps[limit] += 1
    if caps != {PROBE_CAP: 1, BASE_CAP: 327}:
        raise ValueError('expected exactly one 32K first request and 327 original 16K requests')
    if manifest is not None and (manifest['calls'] != len(cases)
            or manifest['sum_reserved_output_tokens'] != sum(cap * n for cap, n in caps.items())
            or manifest['sum_input_bytes'] != sum(c['input_bytes'] for c in cases)):
        raise ValueError('aggregate request scope differs from the frozen manifest')


def prepare(previous, source, output):
    previous, source, output = (p.resolve() for p in (previous, source, output))
    actor = previous.parent
    if (source.parent != actor or output.parent != actor or source == output
            or source.exists() or output.exists()):
        raise ValueError('use fresh source and execution directories inside the collection')
    original, plan, reused, failures, receipts = continuation.verified_cases(previous)
    report = review.read(previous / 'report.json')
    replay = actor / 'correction_replay_20261129'
    card = replay / 'replay_card.json'
    offline_scope = review.read(replay / 'review_scope.json')
    if (original['operation_id'] != ORIGINAL or len(reused) != 115 or len(failures) != 1
            or failures[0]['case_id'] != PROBE_CASE or report['stop'] != PROBE_CASE
            or report['results'][-1]['case_id'] != PROBE_CASE
            or report['results'][-1]['usage']['completion_tokens'] != BASE_CAP
            or review.sha(card) != offline_scope['replay_card_sha256']
            or offline_scope['review_manifest_sha256'] != review.sha(previous / 'manifest.json')
            or offline_scope['review_plan_sha256'] != review.sha(previous / 'plan.json')
            or set(offline_scope['episode_ids']) != {e['episode_id'] for e in plan['episodes']}):
        raise ValueError('closed review and verified correction scope do not match the known truncation')

    cases = [case for case in plan['cases'] if case['rows'][0] not in reused]
    first = cases[0]
    if first != failures[0] or first['body']['max_tokens'] != BASE_CAP:
        raise ValueError('the original failed request must lead the resumed range')
    body = {**first['body'], 'max_tokens': PROBE_CAP}
    cases[0] = {**first, 'body': body, 'body_sha256': review.value_sha(body),
                'input_bytes': review.input_bytes(body['messages'], body)}
    verify_work(cases)
    remaining = {row for case in cases for row in case['rows']}
    if (set(reused) & remaining or len(remaining) != len(cases)
            or reviewed_rows(plan) != set(reused) | remaining or len(plan['cases']) != 443):
        raise ValueError('original full-episode review coverage must be exactly preserved')

    source.mkdir()
    output.mkdir()
    (source / 'replay_card.json').symlink_to(card)
    (source / 'decisions.jsonl').symlink_to(replay / 'decisions.jsonl')
    coverage_path = source / 'continuation_coverage.json'
    review.write(coverage_path, {'previous_review': str(previous), 'previous_operation_id': ORIGINAL,
        'previous_report_sha256': review.sha(previous / 'report.json'), 'reused_rows': sorted(reused),
        'new_rows': sorted(remaining), 'first_case': PROBE_CASE, 'first_case_output_cap': PROBE_CAP,
        'remaining_case_output_cap': BASE_CAP, 'previous_truncated_case_used_as_verdict': False})
    files = {**original['source_sha256'], **receipts}
    failed_receipt = previous / (report['results'][-1]['reservation_id'] + '_response.json')
    for path in (Path(__file__).resolve(), Path(continuation.__file__).resolve(), coverage_path, failed_receipt,
                 replay / 'review_scope.json', source / 'replay_card.json', source / 'decisions.jsonl',
                 *(previous / name for name in ('manifest.json', 'report.json', 'OPERATION_CLOSED.json',
                     'execution_started.json', 'current_review_grant.json', 'authorized_control.json'))):
        files[str(path)] = review.sha(path)
    operation_id = 'system_review_' + uuid4().hex[:16]
    paths = {name: output / name for name in ('plan.json', 'pending_grant.json', 'pending_control.json')}
    review.write(paths['plan.json'], {**plan, 'operation_id': operation_id, 'cases': cases,
                                     'source_plan': str(coverage_path), 'source_plan_sha256': review.sha(coverage_path)})
    review.write(paths['pending_grant.json'], {'schema': 'current_operation_accounting_only_v1',
        'user_authorized': False, 'operation_id': operation_id, 'operation_root': str(output),
        'task_ids': [episode['task_id'] for episode in plan['episodes']],
        'scope': 'one 32768-token continuation request, then 327 exact 16384-token requests after a complete first response'})
    cfg = review.read(previous / 'pending_control.json')
    cfg.update(batch_id=operation_id, max_output_tokens=PROBE_CAP, operation_plan=str(paths['plan.json']))
    review.write(paths['pending_control.json'], cfg)
    files.update({str(path): review.sha(path) for path in paths.values()})
    manifest = {'operation_id': operation_id, 'source_sha256': files, 'api_profile_sha256': review.PROFILE_SHA256,
                'model': original['model'], 'endpoint': original['endpoint'], 'calls': len(cases),
                'sum_input_bytes': sum(case['input_bytes'] for case in cases), 'max_output_tokens_each': PROBE_CAP,
                'sum_reserved_output_tokens': sum(case['body']['max_tokens'] for case in cases), 'requests_sent': 0}
    review.write(output / 'manifest.json', manifest)
    whole_chains = sum(case['case_id'].startswith('whole_chain_') for case in cases)
    scope = {**offline_scope, 'review_execution': str(output), 'review_operation_id': operation_id,
             'review_manifest_sha256': review.sha(output / 'manifest.json'), 'review_plan_sha256': review.sha(paths['plan.json']),
             'previous_review_operation_id': ORIGINAL, 'requests': len(cases), 'reused_responses': len(reused),
             'source_pages': len(cases) - whole_chains, 'whole_chains': whole_chains,
             'first_case': PROBE_CASE, 'first_case_output_cap': PROBE_CAP, 'remaining_case_output_cap': BASE_CAP,
             'input_bytes': manifest['sum_input_bytes'], 'max_output_tokens_each': PROBE_CAP,
             'max_output_tokens_total': manifest['sum_reserved_output_tokens']}
    review.write(source / 'review_scope.json', scope)
    return scope


def send_case(output, cfg, plan_digest, case, key):
    import httpx

    request = case['body']
    cap = request['max_tokens']
    if review.endpoint_for_model('deepseek-flash') != review.ENDPOINT:
        raise ValueError('independent review endpoint changed')
    reservation = review.accounting.reserve(cfg, 'deepseek-flash', case['input_bytes'], cap,
        request['messages'], request, purpose='source_bound_semantic_review_20261114',
        request_scope=str(output / 'review.api.jsonl'),
        probe={'plan_sha256': plan_digest, 'case_id': case['case_id']})
    status = usage = failure = judgment = financial_error = None
    try:
        with (output / 'review.api.jsonl').open('a') as stream:
            stream.write(json.dumps({'case_id': case['case_id'], 'reservation_id': reservation['id'],
                                     'body_sha256': case['body_sha256']}) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        with httpx.Client(timeout=300, trust_env=False, transport=httpx.HTTPTransport(retries=0),
                          follow_redirects=False) as client:
            response = review.post(client, review.ENDPOINT, key, request, 300)
        status, raw = response.status_code, response.content
        review.write(output / (reservation['id'] + '_response.json'), {
            'case_id': case['case_id'], 'http_status': status, 'raw_response_b64': base64.b64encode(raw).decode(),
            'raw_response_sha256': sha256(raw).hexdigest(), 'body_sha256': case['body_sha256']})
        data = response.json()
        usage = review.read_usage(data) if status == 200 else None
        if status != 200 or usage is None or data.get('model') != 'deepseek-flash' or usage['completion_tokens'] > cap:
            financial_error = 'http_identity_usage_or_cap'
            raise ValueError(financial_error)
        choice = data['choices'][0]
        if choice['finish_reason'] != 'stop':
            raise ValueError('incomplete review: ' + str(choice['finish_reason']))
        judgment = review.validate(choice['message'], case['rows'])
    except Exception as error:
        failure = {'kind': type(error).__name__, 'message': str(error)}
        if usage is None:
            financial_error = financial_error or 'unknown_usage'
    finally:
        settled = review.accounting.settle(reservation, usage, status, failure_reason=financial_error)
    return {'case_id': case['case_id'], 'rows': case['rows'], 'judgment': judgment,
            'transport_and_format_passed': failure is None, 'calibration_passed': not case['expected_calibration']
            or judgment is not None and judgment['rows'][0]['verdict'] == case['expected_calibration'],
            'error': failure, 'reservation_id': reservation['id'], 'usage': usage,
            'settlement_halt': settled.get('halt_reason'), 'data_accepted': False}


def execute(output, reply):
    manifest, plan = review.check(output)
    cases = plan['cases']
    verify_work(cases, manifest)
    expected = '授权续审 ' + manifest['operation_id']
    if reply.strip().replace('**', '').replace('`', '').rstrip('。 .') != expected:
        raise PermissionError('actual reply must explicitly authorize this frozen continuation ID')
    if any((output / name).exists() for name in ('OPERATION_CLOSED.json', 'STOP_REQUESTED.json', 'execution_started.json')):
        raise PermissionError('closed or started execution does not reopen')
    if review.endpoint_for_model('deepseek-flash') != review.ENDPOINT or manifest['endpoint'] != review.ENDPOINT:
        raise ValueError('independent review endpoint changed')

    results, stop = [], None
    with (output / 'review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        authorization = review.authorize(output, reply)
        print(json.dumps(authorization), flush=True)
        grant_path = output / 'current_review_grant.json'
        control_path = output / 'authorized_control.json'
        grant, cfg = review.read(grant_path), review.read(control_path)
        if (grant['manifest_sha256'] != review.sha(output / 'manifest.json') or grant['calls'] != len(cases)
                or cfg['max_output_tokens'] != PROBE_CAP
                or cfg['operation_fee_waiver']['sha256'] != review.sha(grant_path)
                or review.sha(control_path) != review.read(output / 'authorized_control_identity.json')['sha256']):
            raise PermissionError('continuation grant and control must match the exact plan')
        key = review.credential('deepseek-flash')
        plan_digest = review.value_sha(plan)
        review.write(output / 'execution_started.json', {'at': time.time(), 'grant_sha256': review.sha(grant_path)})
        try:
            for case in cases:
                if (output / 'STOP_REQUESTED.json').exists():
                    raise RuntimeError('user review stop')
                result = send_case(output, cfg, plan_digest, case, key)
                review.write(output / (case['case_id'] + '.json'), result)
                results.append(result)
                print(json.dumps({'case': case['case_id'], 'transport_and_format_passed': result['transport_and_format_passed'],
                                  'calibration_passed': result['calibration_passed']}), flush=True)
                if not result['transport_and_format_passed'] or not result['calibration_passed'] or result['settlement_halt']:
                    stop = case['case_id']
                    break
        except Exception as error:
            stop = {'kind': type(error).__name__, 'message': str(error)}
            raise
        finally:
            review.write(output / 'report.json', {'operation_id': manifest['operation_id'], 'results': results,
                         'stop': stop, 'accepted_for_training': False, 'automatic_retry': False})
            review.write(output / 'OPERATION_CLOSED.json', {'at': time.time(), 'automatic_continuation': False})
    return {'completed': len(results), 'expected': len(cases), 'stop': stop}


def finalize(output):
    manifest, plan, completed, _, _ = continuation.verified_cases(output, complete=True)
    coverage = review.read(plan['source_plan'])
    previous = Path(coverage['previous_review'])
    original_manifest, original, reused, failures, _ = continuation.verified_cases(previous)
    if (original_manifest['operation_id'] != ORIGINAL or len(failures) != 1 or failures[0]['case_id'] != PROBE_CASE
            or sorted(reused) != coverage['reused_rows'] or sorted(completed) != coverage['new_rows']
            or set(reused) & set(completed) or reviewed_rows(original) != set(reused) | set(completed)
            or plan['episodes'] != original['episodes']):
        raise ValueError('combined independent review has missing, mismatched, or duplicated evidence')

    episodes = []
    for episode in original['episodes']:
        verdicts = [{**reused[row], 'review_operation_id': ORIGINAL} if row in reused else
                    {**completed[row], 'review_operation_id': manifest['operation_id']} for row in episode['rows_0based']]
        episodes.append({'run_id': episode['episode_id'], 'task_id': episode['task_id'], 'whole_episode_reviewed': True,
                         'accepted': all(row['verdict'] == 'acceptable' for row in verdicts),
                         'audit_sha256': episode['audit_sha256'], 'result_sha256': episode['result_sha256'], 'verdicts': verdicts})
    semantic_path = output / 'semantic_review.json'
    semantics = {'operation_manifest_sha256': original['operation_manifest_sha256'], 'reviewer_independent': True,
                 'reviewer_model': manifest['model'], 'reviewer_endpoint': manifest['endpoint'], 'episodes': episodes,
                 'review_manifest_sha256': review.sha(output / 'manifest.json'),
                 'review_report_sha256': review.sha(output / 'report.json'),
                 'previous_review_manifest_sha256': review.sha(previous / 'manifest.json'),
                 'previous_review_report_sha256': review.sha(previous / 'report.json'), 'formal_training_activated': False}
    review.write(semantic_path, semantics)
    card = review.read(Path(plan['source_plan']).parent / 'replay_card.json')
    accepted = {episode['run_id'] for episode in episodes if episode['accepted']}
    evaluation = {'reviewed_episodes': len(episodes), 'accepted_episodes': len(accepted),
        'accepted_by_split': {split: sum(i in accepted for i in ids) for split, ids in card['candidates_by_split'].items()},
        'semantic_review_sha256': review.sha(semantic_path)}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def run(output, reply):
    outcome = execute(output, reply)
    if outcome['stop'] is not None or outcome['completed'] != outcome['expected']:
        return {'status': 'review_stopped', 'execution': outcome}
    evaluation = finalize(output)
    result = {'status': 'review_completed', 'execution': outcome, 'evaluation': evaluation}
    if all(evaluation['accepted_by_split'].values()):
        _, plan = review.check(output)
        source = Path(plan['source_plan']).parent
        dataset = output.parent / 'correction_dataset_20261129'
        subprocess.run(['/opt/industrial-envs/env-verl/bin/python',
                        str(review.ROOT / 'scripts/industrial/prepare_system_correction_sft_20261129.py'),
                        'freeze-dataset', str(source), str(dataset)], check=True)
        result.update(status='dataset_frozen', dataset=str(dataset))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    prepare_mode = modes.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        prepare_mode.add_argument(name, type=Path)
    execute_mode = modes.add_parser('execute')
    execute_mode.add_argument('output', type=Path)
    execute_mode.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    if args.mode == 'prepare':
        result = prepare(args.previous, args.source, args.output)
    else:
        output = args.output.resolve()
        result = run(output, args.reply_file.read_text())
        review.write(output / 'review_workflow.json', result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
