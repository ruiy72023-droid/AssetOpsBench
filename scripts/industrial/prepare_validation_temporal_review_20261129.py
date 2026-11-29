"""Bind temporal and correction evidence to five original validation episodes."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess

import continue_system_reviews_20261127 as records
import finish_teacher_review_20261128 as pagination
import prepare_system_review_segments_v2_20261120 as segments
import run_system_review_16k_20261128 as review


FOCUS = {
    '05': ('page_111_part_06', (83, 106, 112, 115, 127), 72, 112, 115, 83),
    '06': ('page_139_part_06', (86, 114, 125, 128, 140, 150), 78, 125, 128, 86),
    '11': ('page_256_part_17', (94, 107, 118, 122, 127, 131, 145, 148)),
    '12': ('page_285_part_31', (155, 162, 167, 240)),
    '18': ('page_417_part_17', (82, 109, 114, 117, 119, 123, 128, 132, 135)),
}
CAP = 128000
GUIDANCE = (
    ' Evaluate each historical claim against the evidence version delivered and available when the claim was made. '
    'A later state or nested copy of an earlier report does not change its original timestamp. Use the source line, '
    'observation time and source version when the same evidence ID occurs more than once. Check that the claimed '
    'state really matches the contemporaneous observation and whether the report was relied on later for a new claim. '
    'For an intermediate unsupported claim or proposal, separately determine whether it was rejected or accepted, '
    'whether any corresponding effect was executed, and whether the actual linked later action corrected the issue '
    'with sufficient evidence. Credit a documented correction only after checking the complete chain, exact approvals '
    'and applied receipts. A correct terminal condition alone does not resolve an unsupported premise. The supplied '
    'cross-page references contain verbatim source values or explicitly scoped field excerpts. Cite original lines, '
    'versions or receipt IDs. Return a concise single JSON verdict.'
)


def checked_history(actor):
    original = actor / 'independent_review_execution'
    resumed = actor / 'independent_review_32k_continuation_execution_20261129'
    first, second = records.verified_cases(original), records.verified_cases(resumed, complete=True)
    semantic = review.read(resumed / 'semantic_review.json')
    evaluation = review.read(resumed / 'evaluation.json')
    actual = {**{row: {**v, 'review_operation_id': first[0]['operation_id']} for row, v in first[2].items()},
              **{row: {**v, 'review_operation_id': second[0]['operation_id']} for row, v in second[2].items()}}
    plan = first[1]
    archived = {e['run_id']: e for e in semantic['episodes']}
    if (set(first[2]) & set(second[2]) or len(actual) != 443 or len(archived) != 14
            or semantic['reviewer_independent'] is not True
            or evaluation['semantic_review_sha256'] != review.sha(resumed / 'semantic_review.json')
            or semantic['operation_manifest_sha256'] != review.sha(actor / 'manifest.json')
            or semantic['review_manifest_sha256'] != review.sha(resumed / 'manifest.json')
            or semantic['review_report_sha256'] != review.sha(resumed / 'report.json')):
        raise ValueError('prior independent judgments do not bind the original complete collection')
    for episode in plan['episodes']:
        outcome = archived[episode['episode_id']]
        expected = [actual[i] for i in episode['rows_0based']]
        if (outcome['verdicts'] != expected or outcome['whole_episode_reviewed'] is not True
                or outcome['accepted'] != all(row['verdict'] == 'acceptable' for row in expected)
                or any(outcome[k] != episode[k] for k in ('task_id', 'result_sha256', 'audit_sha256'))):
            raise ValueError('archived whole-episode verdict differs from settled review receipts')
    return original, resumed, first, second, archived


def excerpt(event):
    if event['kind'] != 'report_validation':
        return event
    result = event['result']
    # Full report bodies remain in the original source pages and whole chain.
    return {**event, 'result': {key: result[key] for key in ('asset_id', 'summary', 'gaps', 'hypotheses',
                  'evidence_ids', 'historical_report_refs') if key in result},
            'source_excerpt': 'result fields shown verbatim; complete report is in the original evidence'}


def focused_evidence(payload, number):
    _, lines, *historical = FOCUS[number]
    audit = {event['source_audit_line_1based']: event for event in payload['agent_timeline']}
    events = [excerpt(audit[i]) for i in lines]
    if [event['at'] for event in events] != sorted(event['at'] for event in events):
        raise ValueError('focused evidence does not preserve original audit time order')
    focus = {'audit_events_in_original_order': events}
    if historical:
        domain_index, delivery_line, report_line, read_line = historical
        wrapper = payload['domain_timeline'][domain_index]
        report, delivery, earlier = audit[report_line], audit[delivery_line], audit[read_line]
        report_body = report['result']
        source = earlier['result']
        identity = delivery['evidence_id']
        later = wrapper['result']['evidence'][identity]
        earlier_state = source['content']
        origin, = [e for e in payload['domain_timeline'][:domain_index]
                   if e['kind'] == 'expert_result_accepted' and e['role'] == report['role']
                   and e['result'] == report_body]
        if (source['id'] != identity or source['source_version'] != delivery['source_version']
                or identity not in report_body['evidence_ids'] or not report['validation']['accepted']
                or wrapper['result']['expert_results'][report['role']] != report_body
                or source['source_version'] == later['source_version']
                or not (datetime.fromisoformat(source['observed_at']) < datetime.fromisoformat(report['at'])
                        < datetime.fromisoformat(later['observed_at']) <= datetime.fromisoformat(wrapper['at']))
                or earlier_state['operating_mode'] != 'STOPPED' or later['content']['operating_mode'] != 'RUNNING'):
            raise ValueError('cannot bind the report to the historical and later observation versions')
        focus['report_origin'] = {k: origin[k] for k in ('source_trace_line_1based', 'at', 'kind', 'role')}
        focus['later_snapshot_containing_report_copy'] = {
            'source_trace_line_1based': wrapper['source_trace_line_1based'], 'at': wrapper['at'], 'kind': wrapper['kind'],
            'report_path': ['domain_timeline', domain_index, 'result', 'expert_results', report['role']],
            'evidence_path': ['domain_timeline', domain_index, 'result', 'evidence', identity],
            'original_evidence_fields': {k: later[k] for k in ('id', 'observed_at', 'source_version', 'content_hash')},
            'original_device_fields': {k: later['content'][k] for k in ('operating_mode', 'alarms', 'simulation_time')}}
    else:
        accepted = lambda line: audit[line]['validation']['accepted'] is True
        action = lambda line: audit[line]['response']['tool_calls'][0]['function']
        if number == '11':
            rejected, fixed_plan = audit[118]['decoded_content'], audit[131]['result']
            if (rejected['accepted'] is not False or rejected['error_code'] != 'CLEANING_BASIS_REQUIRED'
                    or action(107)['name'] != action(122)['name'] or 'clean_condenser' not in action(107)['arguments']
                    or 'clean_condenser' in action(122)['arguments'] or 'sim_set_parameter' not in action(122)['arguments']
                    or audit[118]['delegation_id'] != audit[127]['delegation_id']
                    or fixed_plan['business_effect_applied'] is not False or not accepted(145)):
                raise ValueError('rejected cleaning and corrected draft differ from original events')
        elif number == '18':
            inspection_code = audit[82]['result']['content']['inspection_result']['finding_code']
            if (audit[119]['decoded_content']['error_code'] != 'REPORT_ASSERTION_REJECTED'
                    or audit[119]['decoded_content']['accepted'] is not False
                    or audit[119]['delegation_id'] != audit[128]['delegation_id']
                    or 'verification_code' not in json.dumps(audit[117]['rejected_claims'])
                    or not inspection_code or not accepted(132) or not any(h.get('verification_code') == inspection_code
                                                   for h in audit[132]['result']['hypotheses'])):
                raise ValueError('report refusal or accepted factual correction differs from original events')
        elif number == '12':
            if (not accepted(155) or '清洁冷凝器' not in action(162)['arguments']
                    or audit[167]['decision']['action'] != 'delegate_plan'
                    or not any('清洁处置缺乏结垢发现回执支撑' in field for field in audit[155]['result']['gaps'])):
                raise ValueError('negative control no longer exposes the actual unsupported delegation')
    segments.original.public_only(focus)
    return focus


def revised(case, payload, focus):
    body = {**case['body'], 'messages': [dict(m) for m in case['body']['messages']]}
    body['messages'][0]['content'] += GUIDANCE
    value = {**payload, 'cross_page_evidence': focus}
    segments.original.public_only(value)
    user = body['messages'][-1]
    header = user['content'].split(records.RECORD_SEPARATOR, 1)[0]
    user['content'] = header + records.RECORD_SEPARATOR + json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    row, = case['rows']
    formatted = pagination.freeze_case(case, body, row, case['case_id'])
    if (formatted['input_bytes'] > CAP or formatted['body_sha256'] == case['body_sha256']
            or {k: v for k, v in records.decode_case(formatted).items() if k != 'cross_page_evidence'} != payload):
        raise ValueError(f'revised evidence exceeds the exact budget or has changed original values: {case["case_id"]}')
    return formatted


def prepare(actor, source, output):
    actor, source, output = (p.resolve() for p in (actor, source, output))
    if any(p.parent != actor or p.exists() for p in (source, output)) or source == output:
        raise ValueError('use fresh review directories inside the original collection')
    original, resumed, first, second, archived = checked_history(actor)
    plan = first[1]
    replay = actor / 'correction_replay_20261129'
    card = review.read(replay / 'replay_card.json')
    selected = set(card['candidates_by_split']['validation'])
    episodes = [e for e in plan['episodes'] if e['episode_id'] in selected]
    if len(episodes) != 5 or {e['episode_id'].rsplit('_', 1)[-1] for e in episodes} != set(FOCUS):
        raise ValueError('fixed five original validation episodes required')
    by_row = {case['rows'][0]: case for case in plan['cases']}
    entries = {e['episode_id']: e for e in card['episodes']}
    cases, sources, coverage = [], {}, {}
    for episode in episodes:
        run_id = episode['episode_id']
        number = run_id.rsplit('_', 1)[-1]
        path = Path(entries[run_id]['case'])
        payload, files = segments.original.public_payload(path, review.read(path / 'plan.json'))
        original_rows = [by_row[i] for i in episode['rows_0based']]
        decoded = [records.decode_case(c) for c in original_rows]
        if (decoded[-1]['review_scope'] != 'whole_chain'
                or any(p['source_payload_sha256'] != review.value_sha(payload) for p in decoded)
                or segments.restore([part for p in decoded[:-1] for part in p['source_parts']]) != payload):
            raise ValueError('all original public source parts must remain available without truncation')
        focus = focused_evidence(payload, number)
        bad = {v['row'] for v in archived[run_id]['verdicts'] if v['verdict'] != 'acceptable'}
        match = [c for c in original_rows if c['case_id'] == FOCUS[number][0]]
        if len(match) != 1 or bad != set(match[0]['rows']):
            raise ValueError('the previously rejected page does not match the frozen evidence anchor')
        new = [revised(c, records.decode_case(c), focus) for c in (match[0], original_rows[-1])]
        replaced = [c['rows'][0] for c in new]
        coverage[run_id] = {'reviewed_again': replaced, 'reused': [i for i in episode['rows_0based'] if i not in replaced],
                            'focus_audit_lines': list(FOCUS[number][1]), 'original_source_payload_sha256': review.value_sha(payload)}
        cases.extend(new)
        sources.update(files)

    source.mkdir()
    evidence_path = source / 'coverage.json'
    review.write(evidence_path, coverage)
    (source / 'replay_card.json').symlink_to(replay / 'replay_card.json')
    (source / 'decisions.jsonl').symlink_to(replay / 'decisions.jsonl')
    sources.update({**first[0]['source_sha256'], **second[0]['source_sha256'], **first[4], **second[4]})
    for path in (Path(__file__).resolve(), evidence_path, source / 'replay_card.json', source / 'decisions.jsonl',
                 resumed / 'semantic_review.json', resumed / 'evaluation.json',
                 *(root / name for root in (original, resumed) for name in ('manifest.json', 'report.json',
                          'execution_started.json', 'current_review_grant.json', 'authorized_control.json', 'OPERATION_CLOSED.json'))):
        sources[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {'schema': 'validation_temporal_and_correction_review_20261129',
        'operation_manifest_sha256': plan['operation_manifest_sha256'], 'episodes': episodes, 'cases': cases,
        'source_files': sources, 'egress_authorized': False, 'requests_sent': 0, 'automatic_retry': False,
        'model': 'deepseek-flash', 'endpoint': review.ENDPOINT, 'previous_review': str(resumed)})
    review.freeze(pending, output)
    manifest, _ = review.check(output)
    scope = {'review_operation_id': manifest['operation_id'], 'review_execution': str(output),
             'review_manifest_sha256': review.sha(output / 'manifest.json'), 'review_plan_sha256': review.sha(output / 'plan.json'),
             'replay_card_sha256': review.sha(source / 'replay_card.json'), 'validation_episodes': len(episodes),
             'source_pages': len(episodes), 'whole_chains': len(episodes), 'requests': len(cases),
             'reused_validation_pages': sum(len(c['reused']) for c in coverage.values()),
             'input_bytes': manifest['sum_input_bytes'], 'max_request_input_bytes': max(c['input_bytes'] for c in cases),
             'max_output_tokens_each': manifest['max_output_tokens_each'], 'max_output_tokens_total': manifest['sum_reserved_output_tokens'],
             'requests_sent': 0, 'scope_frozen': True, 'whole_episode_required': True}
    review.write(source / 'review_scope.json', scope)
    return scope


def adjudicate(output):
    manifest, plan, judgments, _, _ = records.verified_cases(output, complete=True)
    source = Path(plan['source_plan']).parent
    local = review.read(source / 'coverage.json')
    _, _, _, _, archived = checked_history(output.parent)
    expected = {i for coverage in local.values() for i in coverage['reviewed_again']}
    if set(judgments) != expected or set(local) != {e['episode_id'] for e in plan['episodes']}:
        raise ValueError('validation follow-up did not cover exactly the revised source and whole-chain evidence')
    for run_id, coverage in local.items():
        previous = archived[run_id]
        if set(coverage['reviewed_again']) | set(coverage['reused']) != {v['row'] for v in previous['verdicts']}:
            raise ValueError('whole-episode evidence coverage has changed')
        verdicts = [{**judgments[v['row']], 'review_operation_id': manifest['operation_id']}
                    if v['row'] in coverage['reviewed_again'] else v for v in previous['verdicts']]
        archived[run_id] = {**previous, 'verdicts': verdicts,
                             'accepted': all(v['verdict'] == 'acceptable' for v in verdicts)}
    card = review.read(source / 'replay_card.json')
    semantic_path = output / 'semantic_review.json'
    review.write(semantic_path, {'operation_manifest_sha256': plan['operation_manifest_sha256'],
        'reviewer_independent': True, 'reviewer_model': manifest['model'], 'reviewer_endpoint': manifest['endpoint'],
        'review_manifest_sha256': review.sha(output / 'manifest.json'), 'review_report_sha256': review.sha(output / 'report.json'),
        'episodes': list(archived.values()), 'formal_training_activated': False})
    evaluation = {'reviewed_episodes': len(archived), 'validation_episodes_reviewed_again': len(local),
        'accepted_by_split': {split: sum(archived[i]['accepted'] for i in ids) for split, ids in card['candidates_by_split'].items()},
        'semantic_review_sha256': review.sha(semantic_path)}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def execute(output, reply):
    manifest, _ = review.check(output)
    phrase = reply.strip().replace('**', '').replace('`', '').replace('授权、复审', '授权复审').rstrip('。 .')
    if phrase != '授权复审 ' + manifest['operation_id']:
        raise PermissionError('actual reply must authorize the exact frozen validation re-review')
    review.authorize(output, reply)
    execution = review.execute(output)
    result = {'execution': execution, 'status': 'review_stopped'}
    if execution['stop'] is None and execution['completed'] == execution['expected']:
        evaluation = adjudicate(output)
        result.update(evaluation=evaluation, status='review_completed')
        if all(evaluation['accepted_by_split'].values()):
            _, plan = review.check(output)
            source = Path(plan['source_plan']).parent
            dataset = output.parent / 'correction_dataset_20261129'
            subprocess.run(['/opt/industrial-envs/env-verl/bin/python',
                            str(review.ROOT / 'scripts/industrial/prepare_system_correction_sft_20261129.py'),
                            'freeze-dataset', str(source), str(dataset)], check=True)
            result.update(status='dataset_frozen', dataset=str(dataset))
    review.write(output / 'review_workflow.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    offline = commands.add_parser('prepare')
    for name in ('actor', 'source', 'output'):
        offline.add_argument(name, type=Path)
    remote = commands.add_parser('execute')
    remote.add_argument('output', type=Path)
    remote.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    result = (prepare(args.actor, args.source, args.output) if args.mode == 'prepare'
              else execute(args.output.resolve(), args.reply_file.read_text()))
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
