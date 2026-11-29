"""Resume coverage after a closed teacher review, using a new exact-body grant."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sqlite3

import run_system_reviews_20261120 as review

RECORD_SEPARATOR = '\nPUBLIC EPISODE RECORD\n'
ORIGINAL_OPERATION = 'system_review_e819dafa24de46b7'
FRAGMENT_INPUT_LIMIT = 88000


def verified_cases(directory: Path, *, complete=False):
    manifest, plan = review.check(directory)
    report_path = directory / 'report.json'
    report = review.read(report_path)
    started = review.read(directory / 'execution_started.json')
    grant = directory / 'current_review_grant.json'
    config = review.read(directory / 'authorized_control.json')
    if (not (directory / 'OPERATION_CLOSED.json').is_file()
            or report['operation_id'] != manifest['operation_id']
            or started['grant_sha256'] != review.sha(grant)
            or config['operation_fee_waiver']['sha256'] != review.sha(grant)
            or len(report['results']) > len(plan['cases'])):
        raise ValueError('review report is not bound to its closed execution')
    if complete and (report['stop'] is not None or len(report['results']) != len(plan['cases'])):
        raise ValueError('continuation must finish its entire frozen request range')
    output, failed, receipts = {}, [], {}
    with sqlite3.connect('file:' + config['ledger_path'] + '?mode=ro', uri=True) as ledger:
        for case, result in zip(plan['cases'], report['results']):
            if (result['case_id'] != case['case_id'] or result['rows'] != case['rows']
                    or review.value_sha(case['body']) != case['body_sha256']):
                raise ValueError('review response is outside the exact approved scope')
            identity = result['reservation_id']
            response_path = directory / (identity + '_response.json')
            receipt = review.read(response_path)
            raw = base64.b64decode(receipt['raw_response_b64'], validate=True)
            usage = result['usage']
            if (receipt['case_id'] != case['case_id'] or receipt['http_status'] != 200
                    or hashlib.sha256(raw).hexdigest() != receipt['raw_response_sha256']
                    or receipt['body_sha256'] != case['body_sha256'] or not usage
                    or result['settlement_halt']):
                raise ValueError('review has a missing or inconsistent raw receipt')
            response = json.loads(raw)
            settled = ledger.execute(
                'SELECT r.status,r.actual,o.operation_id,o.usage_json FROM reservations r '
                'JOIN operation_accounting o ON r.id=o.reservation_id WHERE r.id=?', (identity,)).fetchone()
            if (not settled or settled[:3] != ('http_200', usage['total_tokens'], manifest['operation_id'])
                    or json.loads(settled[3]) != usage
                    or review.read_usage(response) != usage or response['model'] != manifest['model']
                    or usage['completion_tokens'] > case['body']['max_tokens']):
                raise ValueError('review has no matching settled actual usage')
            choice = response['choices'][0]
            if not result['transport_and_format_passed']:
                if (choice['finish_reason'] != 'length' or result['judgment'] is not None
                        or choice['message'].get('content')):
                    raise ValueError('unrecognized review failure requires separate diagnosis')
                failed.append(case)
                continue
            verdict = review.validate(choice['message'], case['rows'])
            if (choice['finish_reason'] != 'stop' or verdict != result['judgment']
                    or not result['calibration_passed'] or
                    (case['expected_calibration'] and
                     verdict['rows'][0]['verdict'] != case['expected_calibration'])):
                raise ValueError('review judgment or calibration failed verification')
            for row in verdict['rows']:
                if row['row'] in output:
                    raise ValueError('duplicate judgment in this review')
                output[row['row']] = row
            receipts[str(response_path)] = review.sha(response_path)
    return manifest, plan, output, failed, receipts


def revised_case(case, row, payload, fragment=None):
    body = {**case['body'], 'thinking': {'type': 'disabled'}, 'reasoning_effort': 'none'}
    messages = [dict(message) for message in body['messages']]
    body['messages'] = messages
    if fragment is not None:
        payload = {**payload, 'page_fragment_index_0based': fragment}
    messages[-1]['content'] = ('REQUESTED_ROW_IDS: ' + json.dumps([row]) + RECORD_SEPARATOR
                               + json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    size = review.input_bytes(messages, body)
    if size > 128000:
        raise ValueError('revised request exceeds the fixed input cap')
    return {**case, 'case_id': f'continuation_{"cal" if row < 0 else "row"}_{abs(row):03d}',
            'rows': [row], 'body': body, 'input_bytes': size, 'body_sha256': review.value_sha(body)}


def decode_case(case):
    return json.loads(case['body']['messages'][-1]['content'].split(RECORD_SEPARATOR, 1)[1])


def split_failed_page(case, extra_row):
    payload = decode_case(case)
    if payload['review_scope'] != 'source_page':
        raise ValueError('only an uncompleted source page can be subdivided')
    parts = payload['source_parts']
    sizes = [len(json.dumps(part, ensure_ascii=False).encode()) for part in parts]
    half = sum(sizes) / 2
    total = 0
    cut = 0
    for cut, size in enumerate(sizes, 1):
        total += size
        if total >= half:
            break
    if not 0 < cut < len(parts):
        raise ValueError('cannot divide this source page at an original source boundary')
    revised = [revised_case(case, row, {**payload, 'source_parts': subset}, fragment)
               for fragment, (row, subset) in enumerate(zip((case['rows'][0], extra_row),
                                                           (parts[:cut], parts[cut:]), strict=True))]
    restored = [part for item in revised for part in decode_case(item)['source_parts']]
    if restored != parts or max(item['input_bytes'] for item in revised) > FRAGMENT_INPUT_LIMIT:
        raise ValueError('failed source page did not split losslessly within its revised scope')
    return revised


def prepare(previous: Path, source: Path, output: Path):
    previous, source, output = (p.resolve() for p in (previous, source, output))
    manifest, plan, reused, failures, receipts = verified_cases(previous)
    if (manifest['operation_id'] != ORIGINAL_OPERATION or len(failures) != 1
            or sorted(reused) != [-3, -2, -1, 0, 1] or failures[0]['rows'] != [2]):
        raise ValueError('continuation does not match the known closed teacher review')
    original = review.read(Path(plan['source_plan']))
    if review.sha(plan['source_plan']) != plan['source_plan_sha256']:
        raise ValueError('closed review source plan is different')
    if source.parent != Path(plan['source_plan']).parent.parent or output.parent != source.parent:
        raise ValueError('new review directories must remain under the original actor operation')

    extra = max(case['rows'][0] for case in plan['cases']) + 1
    work, row_map = [], {}
    for case in plan['cases']:
        row = case['rows'][0]
        if row >= 0 and row in reused:
            continue
        new = (split_failed_page(case, extra) if case == failures[0] else
               [revised_case(case, row, decode_case(case))])
        work.extend(new)
        if row >= 0:
            row_map[str(row)] = [item['rows'][0] for item in new]
    expected = {row for episode in plan['episodes'] for row in episode['rows_0based']}
    if expected != set(map(int, row_map)) | {0, 1} or len({item['body_sha256'] for item in work}) != len(work):
        raise ValueError('coverage gap or duplicate exact body in continuation')
    if {item['body_sha256'] for item in work} & {item['body_sha256'] for item in plan['cases']}:
        raise ValueError('the revised batch contains an original body')

    source.mkdir()
    coverage = {'original_review_path': str(previous), 'original_review_id': manifest['operation_id'],
                'original_report_sha256': review.sha(previous / 'report.json'),
                'reused_original_rows': [0, 1], 'new_rows_by_original_row': row_map,
                'source_page_partition_preserved': True, 'new_thinking': 'disabled'}
    coverage_file = source / 'continuation_coverage.json'
    review.write(coverage_file, coverage)
    files = {**original['source_files'], **manifest['source_sha256'], **receipts}
    for path in (Path(__file__).resolve(), coverage_file, previous/'manifest.json', previous/'report.json',
                 previous/'OPERATION_CLOSED.json', previous/'current_review_grant.json',
                 previous/'authorized_control.json', previous/'execution_started.json'):
        files[str(path)] = review.sha(path)
    pending = {**original, 'schema': 'teacher_review_continuation_20261127', 'cases': work,
               'source_files': files, 'continued_from': manifest['operation_id']}
    pending_path = source / 'review_plan_NOT_AUTHORIZED.json'
    review.write(pending_path, pending)
    return review.prepare(pending_path, output)


def finalize(output: Path):
    output = output.resolve()
    manifest, plan, completed, failures, _ = verified_cases(output, complete=True)
    coverage = review.read(Path(plan['source_plan']).parent / 'continuation_coverage.json')
    previous = Path(coverage['original_review_path'])
    original_manifest, original_plan, original, _, _ = verified_cases(previous)
    if failures or original_manifest['operation_id'] != coverage['original_review_id']:
        raise ValueError('incomplete or mismatched teacher review coverage')
    episodes = []
    for episode in original_plan['episodes']:
        verdicts = []
        for row in episode['rows_0based']:
            if row in coverage['reused_original_rows']:
                verdicts.append({**original[row], 'original_row': row,
                                 'review_operation_id': original_manifest['operation_id']})
            else:
                verdicts.extend({**completed[r], 'original_row': row, 'review_operation_id': manifest['operation_id']}
                                for r in coverage['new_rows_by_original_row'][str(row)])
        episodes.append({'run_id': episode['episode_id'], 'task_id': episode['task_id'],
                         'accepted': all(row['verdict'] == 'acceptable' for row in verdicts),
                         'whole_episode_reviewed': True, 'verdicts': verdicts,
                         'result_sha256': episode['result_sha256'], 'audit_sha256': episode['audit_sha256']})
    program = original_plan['program_scoring']
    if len(episodes) != program['program_success_count'] or plan['episodes'] != original_plan['episodes']:
        raise ValueError('teacher episode review does not cover the verified program results')
    semantics = {'operation_manifest_sha256': original_plan['operation_manifest_sha256'],
                 'reviewer_independent': True, 'reviewer_model': manifest['model'],
                 'reviewer_endpoint': manifest['endpoint'], 'episodes': episodes,
                 'program_scoring_version': program['version'],
                 'archived_program_scoring_version': program['archived_version'],
                 'review_manifests': {operation['operation_id']: review.sha(path/'manifest.json')
                                      for operation, path in ((original_manifest, previous), (manifest, output))},
                 'formal_training_activated': False}
    review.write(output / 'semantic_review.json', semantics)
    return {'reviewed_episodes': len(episodes), 'accepted_episodes': sum(row['accepted'] for row in episodes),
            'semantic_review_sha256': review.sha(output/'semantic_review.json')}


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='mode', required=True)
    prepare_parser = commands.add_parser('prepare')
    prepare_parser.add_argument('previous', type=Path)
    prepare_parser.add_argument('source', type=Path)
    prepare_parser.add_argument('output', type=Path)
    finalize_parser = commands.add_parser('finalize')
    finalize_parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = (prepare(args.previous, args.source, args.output) if args.mode == 'prepare' else finalize(args.output))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
