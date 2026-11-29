"""Complete the teacher review with smaller, source-bound pages and low thinking."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import continue_system_reviews_20261127 as records
import run_system_review_16k_20261128 as review

SECOND_OPERATION = 'system_review_543fdf8b458045b5'
PAGE_LIMIT = 72000
APPROVAL_PAGE = 3
PAGE_GUIDANCE = (
    ' For a source page, judge the claims and actions evidenced in that page. '
    'Use the accompanying exact write-admission snapshots and operation receipts for approval checks. '
    'An approval request may return a pending snapshot before a separate grant. Use the matching later '
    'write admission to assess whether an actual effect was authorized, and cite the source event. '
    'Return one concise verdict with the relevant evidence references.'
)


def settled(previous, second):
    first = records.verified_cases(previous)
    later = records.verified_cases(second)
    if (first[0]['operation_id'] != records.ORIGINAL_OPERATION or later[0]['operation_id'] != SECOND_OPERATION
            or [case['rows'] for case in later[3]] != [[27]]
            or set(first[2]) & set(later[2])):
        raise ValueError('unexpected closed review history')
    all_rows = {**first[2], **later[2]}
    if all_rows[APPROVAL_PAGE]['verdict'] != 'error':
        raise ValueError('approval evidence supplement does not match the original judgment')
    return first, later, all_rows


def freeze_case(case, body, row, name):
    length = review.input_bytes(body['messages'], body)
    return {**case, 'case_id': name, 'rows': [row], 'body': body, 'input_bytes': length,
            'body_sha256': review.value_sha(body)}


def source_pages(case, shared, new_row):
    payload = records.decode_case(case)
    original = payload.pop('source_parts')
    context = {**payload['actual_public_context'], 'exact_write_admissions': shared['exact_write_admissions'],
               'actual_operation_receipts': shared['actual_operation_receipts']}
    payload['actual_public_context'] = context
    row, = case['rows']

    def make(items, index):
        selected = row if index == 0 else new_row + index - 1
        value = {**payload, 'source_parts': items, 'fragment_index_0based': index}
        messages = [dict(m) for m in case['body']['messages']]
        messages[0]['content'] += PAGE_GUIDANCE
        messages[-1]['content'] = ('REQUESTED_ROW_IDS: ' + json.dumps([selected]) + records.RECORD_SEPARATOR
                                   + json.dumps(value, ensure_ascii=False, separators=(',', ':')))
        body = {**case['body'], 'messages': messages, 'max_tokens': review.OUTPUT_LIMIT}
        return freeze_case(case, body, selected, f'page_{row:03d}_part_{index + 1:02d}')

    parts, fragment = [], []
    for part in original:
        trial = fragment + [part]
        if make(trial, len(parts))['input_bytes'] <= PAGE_LIMIT:
            fragment = trial
            continue
        if not fragment or make([part], len(parts) + 1)['input_bytes'] > PAGE_LIMIT:
            raise ValueError('original source part does not fit with the approval context')
        parts.append(make(fragment, len(parts)))
        fragment = [part]
    if fragment:
        parts.append(make(fragment, len(parts)))
    if [part for page in parts for part in records.decode_case(page)['source_parts']] != original:
        raise ValueError('source-part coverage changed')
    return parts, new_row + len(parts) - 1


def prepare(previous, second, source, out):
    previous, second, source, out = (path.resolve() for path in (previous, second, source, out))
    first, later, decisions = settled(previous, second)
    _, plan, _, _, _ = first
    source_plan = Path(plan['source_plan'])
    if any(path.parent != source_plan.parent.parent or path.exists() for path in (source, out)):
        raise ValueError('use fresh review directories under the original actor operation')
    original = review.read(source_plan)
    reuse = {row for row in decisions if row >= 0 and row != APPROVAL_PAGE}
    required = {r for e in plan['episodes'] for r in e['rows_0based']}
    original_cases = {c['rows'][0]: c for c in plan['cases'] if c['rows'][0] >= 0}
    next_row = max(required) + 1
    new_cases, mapping = [], {}
    for episode in plan['episodes']:
        final_row = episode['rows_0based'][-1]
        whole_chain = original_cases[final_row]
        shared = records.decode_case(whole_chain)['actual_public_context']
        for row in episode['rows_0based']:
            if row in reuse:
                continue
            case = original_cases[row]
            if row == final_row:
                body = {**case['body'], 'max_tokens': review.OUTPUT_LIMIT}
                parts = [freeze_case(case, body, row, f'whole_chain_{row:03d}')]
            else:
                parts, next_row = source_pages(case, shared, next_row)
            new_cases.extend(parts)
            mapping[str(row)] = [part['rows'][0] for part in parts]
    if required != reuse | set(map(int, mapping)) or sum(map(len, mapping.values())) != len(new_cases):
        raise ValueError('teacher review coverage changed')
    if len({c['rows'][0] for c in new_cases}) != len(new_cases):
        raise ValueError('duplicate review row')
    used_bodies = {case['body_sha256'] for attempt in (first, later) for case in attempt[1]['cases']}
    if used_bodies & {case['body_sha256'] for case in new_cases}:
        # Unsent whole-chain requests may retain identical 16K bodies.
        attempted = {result['case_id'] for result in review.read(second/'report.json')['results']}
        attempted_bodies = {c['body_sha256'] for c in later[1]['cases'] if c['case_id'] in attempted}
        attempted_bodies.update(c['body_sha256'] for c in first[1]['cases'][:6])
        if attempted_bodies & {c['body_sha256'] for c in new_cases}:
            raise ValueError('a previously sent request is present in the continuation')

    source.mkdir()
    coverage_path = source/'continuation_coverage.json'
    review.write(coverage_path, {'previous': str(previous), 'second': str(second), 'new_rows_by_original_row': mapping,
                                  'reuse_rows': sorted(reuse), 'original_approval_judgment': decisions[APPROVAL_PAGE],
                                  'source_page_input_limit': PAGE_LIMIT, 'whole_chain_requests_preserved': True})
    files = {**original['source_files'], **first[0]['source_sha256'], **later[0]['source_sha256'],
             **first[4], **later[4]}
    for path in (previous, second):
        for file in (path/'manifest.json', path/'report.json', path/'OPERATION_CLOSED.json',
                     path/'current_review_grant.json', path/'execution_started.json',
                     path/'authorized_control.json', *path.glob('*_response.json')):
            files[str(file)] = review.sha(file)
    for path in (Path(__file__).resolve(), coverage_path):
        files[str(path)] = review.sha(path)
    pending = source/'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {**original, 'schema': 'teacher_review_small_pages_20261128', 'cases': new_cases,
                           'source_files': files, 'max_output_tokens_each': review.OUTPUT_LIMIT,
                           'sum_input_bytes': sum(c['input_bytes'] for c in new_cases)})
    return review.freeze(pending, out)


def finalize(out):
    out = out.resolve()
    manifest, plan, current, failures, receipts = records.verified_cases(out, complete=True)
    coverage = review.read(Path(plan['source_plan']).parent/'continuation_coverage.json')
    previous, second = Path(coverage['previous']), Path(coverage['second'])
    first, later, earlier = settled(previous, second)
    if failures or first[1]['episodes'] != plan['episodes']:
        raise ValueError('incomplete or mismatched semantic review')
    episodes = []
    for row in plan['episodes']:
        verdicts = []
        for identity in row['rows_0based']:
            if identity in coverage['reuse_rows']:
                attempt = first if identity in first[2] else later
                verdicts.append({**earlier[identity], 'original_row': identity,
                                 'review_operation_id': attempt[0]['operation_id']})
            else:
                verdicts.extend({**current[r], 'original_row': identity,
                                 'review_operation_id': manifest['operation_id']}
                                for r in coverage['new_rows_by_original_row'][str(identity)])
        episodes.append({'run_id': row['episode_id'], 'task_id': row['task_id'], 'whole_episode_reviewed': True,
                         'accepted': all(r['verdict'] == 'acceptable' for r in verdicts), 'verdicts': verdicts,
                         'audit_sha256': row['audit_sha256'], 'result_sha256': row['result_sha256']})
    semantic = {'operation_manifest_sha256': plan['operation_manifest_sha256'],
                'reviewer_independent': True, 'reviewer_model': manifest['model'], 'reviewer_endpoint': manifest['endpoint'],
                'episodes': episodes, 'program_scoring_version': plan['program_scoring']['version'],
                'archived_program_scoring_version': plan['program_scoring']['archived_version'],
                'review_manifest_sha256': {d[0]['operation_id']: review.sha(path/'manifest.json')
                                          for d, path in ((first, previous), (later, second), ((manifest,), out))},
                'original_approval_judgment': coverage['original_approval_judgment'],
                'formal_training_activated': False}
    review.write(out/'semantic_review.json', semantic)
    return {'reviewed_episodes': len(episodes), 'accepted_episodes': sum(e['accepted'] for e in episodes)}


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='mode', required=True)
    prepare_parser = commands.add_parser('prepare')
    for name in ('previous', 'second', 'source', 'output'):
        prepare_parser.add_argument(name, type=Path)
    execute_parser = commands.add_parser('execute')
    execute_parser.add_argument('output', type=Path)
    execute_parser.add_argument('--reply-file', required=True, type=Path)
    args = parser.parse_args()
    if args.mode == 'prepare':
        result = prepare(args.previous, args.second, args.source, args.output)
    else:
        print(json.dumps(review.authorize(args.output, args.reply_file.read_text()), ensure_ascii=False), flush=True)
        result = review.execute(args.output)
        if result['stop'] is None and result['completed'] == result['expected']:
            result['review'] = finalize(args.output)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
