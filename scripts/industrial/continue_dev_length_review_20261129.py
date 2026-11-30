"""Freeze and run the remaining dev review after one thinking-budget truncation."""
from __future__ import annotations

import argparse
import fcntl
import json
from pathlib import Path
import time
from uuid import uuid4

import continue_collection_review_20261129 as mixed
import continue_dev_json_review_20261129 as previous_dev
import continue_system_reviews_20261127 as records
import run_system_reviews_20261120 as review


PREVIOUS_OPERATION = 'system_review_7a63d79d96a44fbe'
FAILED_CASE = 'page_052_part_11'
PREVIOUS_VALID = 42
REMAINING = 143


def verified_history(previous):
    manifest, plan, latest, failures, receipts = records.verified_cases(previous)
    report = review.read(previous / 'report.json')
    attempts = report['results']
    last = attempts[-1]
    usage = last['usage']
    if (manifest['operation_id'] != PREVIOUS_OPERATION or len(latest) != PREVIOUS_VALID
            or len(attempts) != PREVIOUS_VALID + 1 or report['stop'] != FAILED_CASE
            or len(failures) != 1 or failures[0] != plan['cases'][PREVIOUS_VALID]
            or last['case_id'] != FAILED_CASE or last['error']['message'] != 'incomplete review: length'
            or failures[0]['body']['max_tokens'] != mixed.BASE_CAP
            or usage['completion_tokens'] != mixed.BASE_CAP
            or usage['completion_tokens_details']['reasoning_tokens'] != mixed.BASE_CAP):
        raise ValueError('previous execution differs from the verified thinking truncation')

    journal = [json.loads(line) for line in (previous / 'review.api.jsonl').read_text().splitlines()]
    expected = [{'case_id': case['case_id'], 'reservation_id': result['reservation_id'],
                 'body_sha256': case['body_sha256']}
                for case, result in zip(plan['cases'][:len(attempts)], attempts, strict=True)]
    if journal != expected or len({entry['reservation_id'] for entry in journal}) != len(journal):
        raise ValueError('previous review journal does not match the attempted prefix')

    proof = review.read(Path(plan['source_plan']).parent / 'continuation_coverage.json')
    first_manifest, original, first, first_receipts, _ = previous_dev.verified_prefix(
        Path(proof['previous_review_path']))
    remaining = plan['cases'][PREVIOUS_VALID:]
    reused = {row: {**item, 'review_operation_id': first_manifest['operation_id']}
              for row, item in first.items()}
    reused.update({row: {**item, 'review_operation_id': manifest['operation_id']}
                   for row, item in latest.items()})
    if (len(reused) != previous_dev.FIRST_VALID + PREVIOUS_VALID or len(remaining) != REMAINING
            or plan['episodes'] != original['episodes']
            or plan['operation_manifest_sha256'] != original['operation_manifest_sha256']
            or remaining != original['cases'][-REMAINING:]):
        raise ValueError('remaining review must match the original suffix exactly')
    previous_dev.check_coverage(original, reused, {r for case in remaining for r in case['rows']})

    filesystem_proof = {**manifest['source_sha256'], **first_receipts, **receipts}
    failed_receipt = previous / (last['reservation_id'] + '_response.json')
    for path in (failed_receipt, *(previous / name for name in (
            'manifest.json', 'report.json', 'review.api.jsonl', 'execution_started.json',
            'OPERATION_CLOSED.json', 'current_review_grant.json', 'authorized_control.json',
            'authorized_control_identity.json'))):
        filesystem_proof[str(path)] = review.sha(path)
    return original, reused, remaining, filesystem_proof


def check_mixed_scope(manifest, plan):
    cases = plan['cases']
    if len(cases) != REMAINING or cases[0]['case_id'] != FAILED_CASE:
        raise ValueError('expected the failed review first in the remaining 143 requests')
    for index, case in enumerate(cases):
        body = case['body']
        expected_cap = mixed.BASE_CAP if index else mixed.PROBE_CAP
        if (body['max_tokens'] != expected_cap or body['model'] != 'deepseek-flash'
                or body['thinking'] != {'type': 'enabled'} or body['reasoning_effort'] != 'low'
                or case['body_sha256'] != review.value_sha(body)
                or case['input_bytes'] != review.input_bytes(body['messages'], body)
                or case['input_bytes'] > 128000):
            raise ValueError('frozen review body or output cap differs')
    if (len({case['body_sha256'] for case in cases}) != REMAINING
            or len({case['case_id'] for case in cases}) != REMAINING
            or any(len(case['rows']) != 1 for case in cases)
            or len({case['rows'][0] for case in cases}) != REMAINING
            or manifest['calls'] != REMAINING or manifest['max_output_tokens_each'] != mixed.PROBE_CAP
            or manifest['sum_reserved_output_tokens'] != sum(c['body']['max_tokens'] for c in cases)
            or manifest['sum_input_bytes'] != sum(c['input_bytes'] for c in cases)):
        raise ValueError('mixed-cap review accounting or coverage differs')


def prepare(previous, source, output):
    previous, source, output = (path.resolve() for path in (previous, source, output))
    if (source.parent != previous.parent or output.parent != previous.parent
            or source == output or source.exists() or output.exists()):
        raise ValueError('use fresh review directories under the same actor execution')
    original, reused, remaining, files = verified_history(previous)
    first = remaining[0]
    body = {**first['body'], 'max_tokens': mixed.PROBE_CAP}
    cases = [{**first, 'body': body, 'body_sha256': review.value_sha(body),
              'input_bytes': review.input_bytes(body['messages'], body)}, *remaining[1:]]
    operation_id = 'system_review_' + uuid4().hex[:16]
    coverage_path = source / 'continuation_coverage.json'
    coverage = {'previous_review_path': str(previous), 'reused_rows': sorted(reused),
                'remaining_rows': [case['rows'][0] for case in cases],
                'previous_first_body_sha256': first['body_sha256'],
                'new_first_body_sha256': cases[0]['body_sha256']}
    plan = {**original, 'operation_id': operation_id, 'cases': cases,
            'source_plan': str(coverage_path), 'automatic_retry': False}
    manifest = {'operation_id': operation_id, 'source_sha256': files,
                'api_profile_sha256': review.PROFILE_SHA256, 'model': 'deepseek-flash',
                'endpoint': review.ENDPOINT, 'calls': len(cases), 'requests_sent': 0,
                'sum_input_bytes': sum(case['input_bytes'] for case in cases),
                'max_output_tokens_each': mixed.PROBE_CAP,
                'sum_reserved_output_tokens': sum(case['body']['max_tokens'] for case in cases)}
    check_mixed_scope(manifest, plan)
    source.mkdir()
    review.write(coverage_path, coverage)
    plan['source_plan_sha256'] = review.sha(coverage_path)
    output.mkdir()
    review.write(output / 'plan.json', plan)
    review.write(output / 'pending_grant.json', {
        'schema': 'current_operation_accounting_only_v1', 'user_authorized': False,
        'operation_id': operation_id, 'operation_root': str(output),
        'task_ids': [episode['task_id'] for episode in plan['episodes']],
        'scope': 'one 32768-token retry, then 142 exact 16384-token requests if the first passes'})
    cfg = review.read(previous / 'pending_control.json')
    cfg.update(batch_id=operation_id, operation_plan=str(output / 'plan.json'),
               max_output_tokens=mixed.PROBE_CAP)
    review.write(output / 'pending_control.json', cfg)
    for path in (coverage_path, Path(__file__).resolve(), Path(mixed.__file__).resolve(),
                 *(output / name for name in ('plan.json', 'pending_grant.json', 'pending_control.json'))):
        files[str(path)] = review.sha(path)
    review.write(output / 'manifest.json', manifest)
    review.check(output)
    scope = {
        'review_operation_id': operation_id, 'previous_review_operation_id': PREVIOUS_OPERATION,
        'reused_review_rows': len(reused), 'total_evidence_and_calibration_rows': previous_dev.TOTAL,
        'requests': len(cases), 'requests_sent': 0, 'first_case': FAILED_CASE,
        'first_case_output_cap': mixed.PROBE_CAP, 'remaining_case_output_cap': mixed.BASE_CAP,
        'exact_unstarted_requests': len(cases) - 1, 'thinking': 'enabled', 'reasoning_effort': 'low',
        'input_bytes': manifest['sum_input_bytes'],
        'max_output_tokens_total': manifest['sum_reserved_output_tokens'],
        'review_manifest_sha256': review.sha(output / 'manifest.json'),
    }
    review.write(source / 'scope.json', scope)
    return scope


def finalize(output):
    manifest, plan, completed, _, _ = records.verified_cases(output, complete=True)
    proof = review.read(plan['source_plan'])
    previous = Path(proof['previous_review_path'])
    original, reused, _, _ = verified_history(previous)
    if (sorted(reused) != proof['reused_rows'] or set(completed) != set(proof['remaining_rows'])
            or plan['episodes'] != original['episodes']
            or plan['operation_manifest_sha256'] != original['operation_manifest_sha256']):
        raise ValueError('complete results do not match the frozen review coverage')
    previous_dev.check_coverage(original, reused, completed)
    summary = review.read(output.parent / 'summary.json')
    if (review.sha(output.parent / 'manifest.json') != original['operation_manifest_sha256']
            or not summary['full_split_measured'] or summary['n'] != 9 or summary['expected_n'] != 9
            or summary['program_success_count'] != len(plan['episodes'])):
        raise ValueError('independent judgments must bind the measured baseline')
    judgments = {**reused, **{row: {**item, 'review_operation_id': manifest['operation_id']}
                             for row, item in completed.items()}}
    episodes = []
    for episode in plan['episodes']:
        verdicts = [judgments[row] for row in episode['rows_0based']]
        episodes.append({'run_id': episode['episode_id'], 'task_id': episode['task_id'],
                         'whole_episode_reviewed': True, 'verdicts': verdicts,
                         'accepted': all(item['verdict'] == 'acceptable' for item in verdicts),
                         'audit_sha256': episode['audit_sha256'], 'result_sha256': episode['result_sha256']})
    semantic = output / 'semantic_review.json'
    review.write(semantic, {'operation_manifest_sha256': original['operation_manifest_sha256'],
        'reviewer_independent': True, 'reviewer_model': manifest['model'], 'reviewer_endpoint': manifest['endpoint'],
        'episodes': episodes, 'review_manifest_sha256': review.sha(output / 'manifest.json'),
        'review_report_sha256': review.sha(output / 'report.json'),
        'previous_review_manifest_sha256': review.sha(previous / 'manifest.json'),
        'previous_review_report_sha256': review.sha(previous / 'report.json')})
    accepted = sum(episode['accepted'] for episode in episodes)
    evaluation = {'fixed_denominator': 9, 'attempted_n': 9, 'program_success_count': len(episodes),
                  'confirmed_primary_success_count': accepted, 'unreviewed_program_success_count': 0,
                  'primary_success_rate_available': True, 'primary_success_rate': accepted / 9,
                  'confirmed_lower_bound': accepted / 9, 'verified_review_rows': len(judgments),
                  'reused_review_rows': len(reused), 'semantic_review_sha256': review.sha(semantic)}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def execute(output, reply):
    manifest, plan = review.check(output)
    check_mixed_scope(manifest, plan)
    expected = '授权基线续审 ' + manifest['operation_id']
    if reply.strip().replace('**', '').replace('`', '').rstrip('。 .') != expected:
        raise PermissionError('the exact new review operation must be explicitly authorized')
    if review.endpoint_for_model(manifest['model']) != manifest['endpoint']:
        raise ValueError('independent review endpoint changed')
    cases = plan['cases']
    plan_digest = review.value_sha(plan)
    results, stop = [], None
    with (output / 'review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any((output / name).exists() for name in (
                'OPERATION_CLOSED.json', 'STOP_REQUESTED.json', 'execution_started.json')):
            raise PermissionError('a stopped or started review cannot reopen')
        key = review.credential(manifest['model'])
        review.authorize(output, reply)
        grant_path = output / 'current_review_grant.json'
        cfg = review.read(output / 'authorized_control.json')
        review.write(output / 'execution_started.json', {'at': time.time(), 'grant_sha256': review.sha(grant_path)})
        try:
            for case in cases:
                if (output / 'STOP_REQUESTED.json').exists():
                    raise RuntimeError('user review stop')
                result = mixed.send_case(output, cfg, plan_digest, case, key)
                review.write(output / (case['case_id'] + '.json'), result)
                results.append(result)
                print(json.dumps({k: result[k] for k in ('case_id', 'transport_and_format_passed',
                                                        'calibration_passed')}), flush=True)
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
    outcome = {'completed': len(results), 'expected': len(cases), 'stop': stop}
    if stop is None and len(results) == len(cases):
        outcome['evaluation'] = finalize(output)
    review.write(output / 'review_workflow.json', outcome)
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    offline = commands.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        offline.add_argument(name, type=Path)
    remote = commands.add_parser('execute')
    remote.add_argument('output', type=Path)
    remote.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    outcome = (prepare(args.previous, args.source, args.output) if args.mode == 'prepare'
               else execute(args.output.resolve(), args.reply_file.read_text()))
    print(json.dumps(outcome, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
