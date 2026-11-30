"""Resume one closed dev review after its specifically verified malformed JSON response."""
from __future__ import annotations

import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import continue_system_reviews_20261127 as records
import run_system_review_16k_20261128 as review
from finish_teacher_review_20261128 import freeze_case


ORIGINAL = 'system_review_da422203f15e4b65'
FAILED_CASE = 'page_000_part_21'
FIRST_VALID = 23
TOTAL = 208
JSON_GUIDANCE = (
    ' Output exactly one complete JSON object. Return one row for the requested integer with the same four required keys. '
    'Use one short sentence for reason and concise source paths or IDs for evidence_refs. '
    'After the evidence_refs array and row object, explicitly close the rows array and the outer object. '
    'Review all supplied evidence under the same standards.'
)


def verified_prefix(previous):
    manifest, plan = review.check(previous)
    original_report = review.read(previous / 'report.json')
    grant_path = previous / 'current_review_grant.json'
    control_path = previous / 'authorized_control.json'
    grant, control = review.read(grant_path), review.read(control_path)
    started = review.read(previous / 'execution_started.json')
    closure = review.read(previous / 'OPERATION_CLOSED.json')
    if (manifest['operation_id'] != ORIGINAL or plan['operation_id'] != ORIGINAL
            or original_report['operation_id'] != ORIGINAL or closure['automatic_continuation'] is not False
            or original_report['stop'] != FAILED_CASE or len(original_report['results']) != FIRST_VALID + 1
            or len(plan['cases']) != TOTAL or grant['user_authorized'] is not True
            or grant['manifest_sha256'] != review.sha(previous / 'manifest.json') or grant['calls'] != TOTAL
            or started['grant_sha256'] != review.sha(grant_path)
            or control['operation_fee_waiver']['sha256'] != review.sha(grant_path)
            or review.read(previous / 'authorized_control_identity.json')['sha256'] != review.sha(control_path)):
        raise ValueError('the original closed review does not match its exact authorized prefix')
    calls = [json.loads(line) for line in (previous / 'review.api.jsonl').read_text().splitlines()]
    results = original_report['results']
    if len(calls) != len(results) or len({c['reservation_id'] for c in calls}) != len(results):
        raise ValueError('original call journal must cover precisely the attempted prefix')
    accepted, receipt_hashes, malformed = {}, {}, None
    with sqlite3.connect('file:' + control['ledger_path'] + '?mode=ro', uri=True) as ledger:
        for index, (case, result, call) in enumerate(zip(plan['cases'][:len(results)], results, calls, strict=True)):
            identity = result['reservation_id']
            if (result['case_id'] != case['case_id'] or result['rows'] != case['rows']
                    or call != {'case_id': case['case_id'], 'reservation_id': identity, 'body_sha256': case['body_sha256']}
                    or review.value_sha(case['body']) != case['body_sha256']):
                raise ValueError('old result differs from its frozen request identity')
            path = previous / (identity + '_response.json')
            receipt = review.read(path)
            raw = base64.b64decode(receipt['raw_response_b64'], validate=True)
            response = json.loads(raw)
            usage = result['usage']
            row = ledger.execute('SELECT r.status,r.actual,o.operation_id,o.model,o.usage_json FROM reservations r '
                                 'JOIN operation_accounting o ON r.id=o.reservation_id WHERE r.id=?', (identity,)).fetchone()
            if (receipt['http_status'] != 200 or receipt['case_id'] != case['case_id']
                    or receipt['body_sha256'] != case['body_sha256'] or sha256(raw).hexdigest() != receipt['raw_response_sha256']
                    or result['settlement_halt'] or not usage or review.read_usage(response) != usage
                    or response['model'] != manifest['model'] or usage['completion_tokens'] > case['body']['max_tokens']
                    or not row or row[:4] != ('http_200', usage['total_tokens'], ORIGINAL, manifest['model'])
                    or json.loads(row[4]) != usage or response['choices'][0]['finish_reason'] != 'stop'):
                raise ValueError('original receipt, finish status or settled usage differs')
            message = response['choices'][0]['message']
            receipt_hashes[str(path)] = review.sha(path)
            if index == FIRST_VALID:
                if (case['case_id'] != FAILED_CASE or result['transport_and_format_passed'] or result['judgment'] is not None
                        or not isinstance(message.get('content'), str) or not message['content']
                        or usage['completion_tokens'] >= case['body']['max_tokens']):
                    raise ValueError('the final original response must be the diagnosed JSON format failure')
                try:
                    review.validate(message, case['rows'])
                except json.JSONDecodeError as error:
                    if result['error'] != {'kind': 'JSONDecodeError', 'message': str(error)} or error.pos != len(message['content']):
                        raise ValueError('raw response does not reproduce the recorded incomplete JSON at the end') from error
                else:
                    raise ValueError('the final original response parsed successfully')
                malformed = {'case_id': case['case_id'], 'body_sha256': case['body_sha256'],
                             'raw_receipt_sha256': review.sha(path), 'finish_reason': 'stop',
                             'completion_tokens': usage['completion_tokens'], 'error': result['error']}
                continue
            verdict = review.validate(message, case['rows'])
            if (verdict != result['judgment'] or not result['transport_and_format_passed'] or not result['calibration_passed']
                    or (case['expected_calibration'] and verdict['rows'][0]['verdict'] != case['expected_calibration'])):
                raise ValueError('cannot reuse earlier judgment that differs from the actual independent result')
            item, = verdict['rows']
            if item['row'] in accepted:
                raise ValueError('duplicate original judgment')
            accepted[item['row']] = item
    if len(accepted) != FIRST_VALID or not malformed:
        raise ValueError('original successful prefix or malformed receipt is incomplete')
    return manifest, plan, accepted, receipt_hashes, malformed


def check_coverage(plan, completed, eventual):
    original = {r for case in plan['cases'] for r in case['rows']}
    episodes = [r for episode in plan['episodes'] for r in episode['rows_0based']]
    calibrations = {r for case in plan['cases'] if case['expected_calibration'] for r in case['rows']}
    if (len(original) != TOTAL or len(episodes) != len(set(episodes)) or set(episodes) & calibrations
            or original != set(episodes) | calibrations or set(completed) & set(eventual)
            or set(completed) | set(eventual) != original):
        raise ValueError('whole-episode evidence or calibration coverage changed across the continuation')


def prepare(previous, source, output):
    previous, source, output = (p.resolve() for p in (previous, source, output))
    if source.parent != previous.parent or output.parent != previous.parent or source == output or source.exists() or output.exists():
        raise ValueError('use fresh review directories inside the same fixed dev operation')
    parent, plan, reused, receipts, malformed = verified_prefix(previous)
    first = plan['cases'][FIRST_VALID]
    if first['body']['max_tokens'] != review.OUTPUT_LIMIT or first['body']['thinking'] != {'type': 'enabled'} \
            or first['body']['reasoning_effort'] != 'low' or first['body']['response_format'] != {'type': 'json_object'}:
        raise ValueError('the original response budget or reviewer mode changed')
    body = {**first['body'], 'messages': [dict(m) for m in first['body']['messages']]}
    body['messages'][0]['content'] += JSON_GUIDANCE
    probe = freeze_case(first, body, first['rows'][0], first['case_id'])
    work = [probe, *plan['cases'][FIRST_VALID + 1:]]
    if (records.decode_case(probe) != records.decode_case(first) or probe['body_sha256'] == first['body_sha256']
            or len({c['body_sha256'] for c in work}) != len(work) or len(work) != TOTAL - FIRST_VALID):
        raise ValueError('continuation must change only the first output instruction')
    rows = [r for case in work for r in case['rows']]
    check_coverage(plan, reused, rows)

    source.mkdir()
    proof_path = source / 'continuation_coverage.json'
    review.write(proof_path, {'previous_review_path': str(previous), 'previous_operation_id': ORIGINAL,
        'reused_original_rows': sorted(reused), 'continuation_rows_in_order': rows,
        'malformed_original_response': malformed, 'first_only_output_instruction_changed': True,
        'remaining_bodies_preserved': len(work) - 1, 'original_evidence_preserved': True})
    files = {**parent['source_sha256'], **receipts}
    for path in (Path(__file__).resolve(), Path(records.__file__).resolve(), proof_path,
                 *(previous / name for name in ('manifest.json', 'report.json', 'OPERATION_CLOSED.json', 'review.api.jsonl',
                        'execution_started.json', 'current_review_grant.json', 'authorized_control.json', 'authorized_control_identity.json'))):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {'schema': 'closed_dev_json_review_continuation_20261129', 'operation_manifest_sha256': plan['operation_manifest_sha256'],
        'episodes': plan['episodes'], 'cases': work, 'source_files': files, 'egress_authorized': False,
        'requests_sent': 0, 'model': parent['model'], 'endpoint': parent['endpoint'], 'automatic_retry': False})
    frozen = review.freeze(pending, output)
    scope = {'review_operation_id': frozen['operation_id'], 'previous_operation_id': ORIGINAL, 'previous_results_reused': len(reused),
             'requests': frozen['calls'], 'first_case': FAILED_CASE, 'remaining_unstarted_cases': len(work) - 1,
             'requests_sent': frozen['requests_sent'], 'total_evidence_and_calibration_rows': TOTAL,
             'input_bytes': frozen['sum_input_bytes'], 'max_output_tokens_each': review.OUTPUT_LIMIT,
             'max_output_tokens_total': frozen['calls'] * review.OUTPUT_LIMIT, 'thinking': 'enabled', 'reasoning_effort': 'low',
             'review_manifest_sha256': review.sha(output / 'manifest.json')}
    review.write(source / 'scope.json', scope)
    return scope


def finalize(output):
    manifest, plan, completed, failures, _ = records.verified_cases(output, complete=True)
    coverage = review.read(Path(plan['source_plan']).parent / 'continuation_coverage.json')
    previous = Path(coverage['previous_review_path'])
    parent, original, old, _, _ = verified_prefix(previous)
    if (failures or plan['episodes'] != original['episodes'] or sorted(old) != coverage['reused_original_rows']
            or set(completed) != set(coverage['continuation_rows_in_order'])
            or plan['operation_manifest_sha256'] != original['operation_manifest_sha256']):
        raise ValueError('continuation cannot establish complete original episode coverage')
    check_coverage(original, old, completed)
    actor = output.parent
    summary = review.read(actor / 'summary.json')
    if (review.sha(actor / 'manifest.json') != original['operation_manifest_sha256']
            or not summary['full_split_measured'] or summary['expected_n'] != 9 or summary['n'] != 9
            or summary['program_success_count'] != len(plan['episodes'])):
        raise ValueError('combined verdicts must bind the actual dev program-passed episodes')
    settled = {row: {**v, 'review_operation_id': parent['operation_id']} for row, v in old.items()}
    settled.update({row: {**v, 'review_operation_id': manifest['operation_id']} for row, v in completed.items()})
    episodes = []
    for episode in original['episodes']:
        verdicts = [settled[r] for r in episode['rows_0based']]
        episodes.append({'run_id': episode['episode_id'], 'task_id': episode['task_id'], 'whole_episode_reviewed': True,
            'accepted': all(v['verdict'] == 'acceptable' for v in verdicts), 'verdicts': verdicts,
            'audit_sha256': episode['audit_sha256'], 'result_sha256': episode['result_sha256']})
    semantic = output / 'semantic_review.json'
    review.write(semantic, {'operation_manifest_sha256': original['operation_manifest_sha256'], 'reviewer_independent': True,
        'reviewer_model': manifest['model'], 'reviewer_endpoint': manifest['endpoint'], 'episodes': episodes,
        'review_manifest_sha256': review.sha(output / 'manifest.json'), 'review_report_sha256': review.sha(output / 'report.json'),
        'previous_review_manifest_sha256': review.sha(previous / 'manifest.json'), 'previous_review_report_sha256': review.sha(previous / 'report.json')})
    accepted = sum(e['accepted'] for e in episodes)
    evaluation = {'fixed_denominator': 9, 'attempted_n': 9, 'program_success_count': len(episodes),
        'confirmed_primary_success_count': accepted, 'unreviewed_program_success_count': 0,
        'primary_success_rate_available': True, 'primary_success_rate': accepted / 9, 'confirmed_lower_bound': accepted / 9,
        'verified_review_rows': len(settled), 'reused_review_rows': len(old), 'semantic_review_sha256': review.sha(semantic)}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def execute(output, reply):
    manifest, _ = review.check(output)
    if reply.strip().replace('**', '').replace('`', '').rstrip('。 .') != '授权基线续审 ' + manifest['operation_id']:
        raise PermissionError('explicit authorization for the new exact continuation is required')
    review.authorize(output, reply)
    result = review.execute(output)
    if result['stop'] is None and result['completed'] == result['expected']:
        result['evaluation'] = finalize(output)
    review.write(output / 'review_workflow.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    offline = modes.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        offline.add_argument(name, type=Path)
    remote = modes.add_parser('execute')
    remote.add_argument('output', type=Path)
    remote.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    result = (prepare(args.previous, args.source, args.output) if args.mode == 'prepare'
              else execute(args.output.resolve(), args.reply_file.read_text()))
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
