"""Freeze symmetric, time-anchored independent reviews for either completed dev arm."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import continue_system_reviews_20261127 as records
import finish_teacher_review_20261128 as pagination
import prepare_collection_review_20261128 as collection
from prepare_validation_temporal_review_20261129 import GUIDANCE
import run_system_review_16k_20261128 as review


segments = collection.segments


def navigation(payload):
    domain = payload['domain_timeline']
    agent = payload['agent_timeline']
    reports = [e for e in domain if e['kind'] == 'expert_result_accepted']
    origins = {(e['role'], review.value_sha(e['result'])): e for e in reports}
    copies = []
    for index, event in enumerate(domain):
        result = event.get('result')
        if not isinstance(result, dict):
            continue
        for role, body in result.get('expert_results', {}).items():
            origin = origins.get((role, review.value_sha(body)))
            if origin and origin['at'] < event['at']:
                copies.append({'copy_path': ['domain_timeline', index, 'result', 'expert_results', role],
                               'copied_at': event['at'], 'original_report_trace_line': origin['source_trace_line_1based'],
                               'original_report_at': origin['at']})

    values, delivery, timeline = {}, [], []
    for index, event in enumerate(agent):
        kind = event['kind']
        result = event.get('result')
        if kind == 'domain_tool_result' and isinstance(result, dict) and isinstance(result.get('content'), dict):
            device = result['content']
            if 'operating_mode' in device and result.get('id') and result.get('source_version'):
                key = (result['id'], result['source_version'])
                values[key] = {'source_audit_line': event['source_audit_line_1based'], 'at': event['at'],
                               'original_evidence_fields': {k: result[k] for k in ('id', 'source_version', 'observed_at') if k in result},
                               'original_state_fields': {k: device[k] for k in ('operating_mode', 'alarms', 'simulation_time') if k in device}}
        if kind == 'model_content_delivered' and event.get('delivery_kind') == 'original':
            key = (event.get('evidence_id'), event.get('source_version'))
            if key in values:
                delivery.append({'original_read': values[key], 'delivery': {k: event[k] for k in (
                    'source_audit_line_1based', 'at', 'model_request_id', 'recipient_role', 'evidence_hash', 'source_version') if k in event}})
        decoded = event.get('decoded_content')
        refused = isinstance(decoded, dict) and (decoded.get('success') is False or decoded.get('accepted') is False)
        if kind in {'coordinator_tool_feedback', 'report_rejected', 'report_validation', 'coordinator_decision'} or refused:
            timeline.append({'public_index': index, **{k: event[k] for k in ('source_audit_line_1based', 'at', 'kind', 'role',
                              'name', 'delegation_id', 'tool_call_id') if k in event}})
            if refused:
                timeline[-1]['tool_feedback'] = {k: decoded[k] for k in ('success', 'accepted', 'error_code') if k in decoded}
            elif kind == 'report_validation':
                timeline[-1]['runtime_accepted'] = event['validation'].get('accepted')
            elif kind == 'coordinator_decision':
                timeline[-1]['decision_action'] = event['decision']['action']
    return {'settled_report_origins': [{k: e[k] for k in ('source_trace_line_1based', 'at', 'role')} for e in reports],
            'historical_report_copies': copies, 'version_bound_device_reads': delivery,
            'accepted_and_rejected_event_index': timeline}


def revised(case, index=None):
    payload = records.decode_case(case)
    origin = dict(payload)
    if index is not None:
        payload['cross_page_evidence'] = index
        payload['cross_page_evidence_policy'] = (
            'Original line and version index for navigating the complete evidence; event adjacency alone does not prove correction. '
            'Check actual original actions, approvals and receipts in the source parts and the whole chain.')
    body = {**case['body'], 'max_tokens': review.OUTPUT_LIMIT,
            'messages': [dict(message) for message in case['body']['messages']]}
    body['messages'][0]['content'] += GUIDANCE
    user = body['messages'][-1]
    header = user['content'].split(records.RECORD_SEPARATOR, 1)[0]
    user['content'] = header + records.RECORD_SEPARATOR + json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    row, = case['rows']
    segments.original.public_only(payload)
    out = pagination.freeze_case(case, body, row, case['case_id'])
    if out['input_bytes'] > segments.CAP:
        raise segments.ReviewHeld(f'{case["case_id"]} exceeds full evidence input cap at {out["input_bytes"]} bytes')
    if {k: v for k, v in records.decode_case(out).items() if k not in ('cross_page_evidence', 'cross_page_evidence_policy')} != origin:
        raise ValueError('temporal review changed an original source value')
    return out


def prepare(operation, source, output, calibration):
    operation, source, output, calibration = (p.resolve() for p in (operation, source, output, calibration))
    if any(p.parent != operation or p.exists() for p in (source, output)):
        raise ValueError('use fresh review directories inside the completed fixed dev arm')
    manifest, summary, closed = (review.read(operation / n) for n in ('manifest.json', 'summary.json', 'OPERATION_CLOSED.json'))
    if (manifest['split'] != 'dev' or summary['n'] != 9 or not summary['full_split_measured']
            or closed['summary_sha256'] != review.sha(operation / 'summary.json')):
        raise ValueError('an independent review requires the actual closed fixed-nine dev run')
    accounting = segments.original.known_remote_usage(operation, manifest)
    calibrations = [c for c in review.read(calibration)['cases'] if c.get('expected_calibration')]
    if [c['rows'][0] for c in calibrations] != [-1, -2, -3]:
        raise ValueError('reference review calibration fixtures changed')
    cases = [revised(c) for c in calibrations]
    episodes, proof, files = [], {}, {str(p): review.sha(p) for p in (
        operation/'manifest.json', operation/'summary.json', operation/'OPERATION_CLOSED.json', calibration, Path(__file__),
        Path(collection.__file__), Path(segments.__file__), Path(segments.original.__file__), Path(pagination.__file__),
        Path(__file__).with_name('prepare_validation_temporal_review_20261129.py'))}
    by_run = {r['run_id']: r for r in summary['records']}
    next_row = 0
    for item in manifest['cases']:
        case = Path(item['path'])
        plan_path = case / 'plan.json'
        plan = review.read(plan_path)
        score = by_run[plan['run_id']]
        if (review.sha(plan_path) != item['plan_sha256'] or review.sha(case/'result.json') != score['result_sha256']
                or review.sha(case/'raw.json') != score['raw_sha256'] or score['task_id'] != plan['public']['task_id']
                or score['program_success'] != review.read(case/'result.json')['success']):
            raise ValueError('review score differs from the original frozen actor evidence')
        if not score['program_success']:
            continue
        work, references, case_proof = collection.episode(case, plan, next_row)
        payload, _ = segments.original.public_payload(case, plan)
        index = navigation(payload)
        updated = []
        for row in work:
            if row['case_id'].startswith('whole_chain_'):
                # The whole request already contains the original reports. Keep the correction order and copy timing links.
                brief = {k: v for k, v in index.items() if k != 'version_bound_device_reads'}
                try:
                    updated.append(revised(row, brief))
                except segments.ReviewHeld:
                    # Full indices remain with all corresponding source pages. Keep just their original navigation keys here.
                    links = {'settled_report_origins': brief['settled_report_origins'],
                             'source_pages_hold_full_time_and_correction_index': True}
                    updated.append(revised(row, links))
            else:
                updated.append(revised(row, index))
        selected = [c['rows'][0] for c in updated]
        if selected != list(range(next_row, next_row + len(updated))):
            raise ValueError('original source-page partitions need a whole-chain row in order')
        next_row += len(updated)
        cases.extend(updated)
        files.update(references)
        episodes.append({'episode_id': plan['run_id'], 'task_id': score['task_id'], 'rows_0based': selected,
                         'result_sha256': score['result_sha256'], 'audit_sha256': review.sha(case/'system_agent_audit.jsonl')})
        proof[plan['run_id']] = {**case_proof, 'time_and_correction_index_sha256': review.value_sha(index)}
    if len(episodes) != summary['program_success_count']:
        raise ValueError('all program-passed complete episodes require independent coverage')
    source.mkdir()
    proof_path = source/'coverage_proof.json'
    review.write(proof_path, proof)
    files[str(proof_path)] = review.sha(proof_path)
    pending = source/'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {'schema': 'same_protocol_dev_temporal_review_20261129',
        'operation_manifest_sha256': review.sha(operation/'manifest.json'), 'episodes': episodes, 'cases': cases,
        'source_files': files, 'egress_authorized': False, 'requests_sent': 0,
        'model': 'deepseek-flash', 'endpoint': review.ENDPOINT, 'automatic_retry': False})
    f = review.freeze(pending, output)
    scope = {'review_operation_id': f['operation_id'], 'review_execution': str(output), 'actor_operation_id': manifest['operation_id'],
             'program_success_count': summary['program_success_count'], 'fixed_denominator': 9,
             'source_pages': next_row - len(episodes), 'whole_chains': len(episodes), 'calibrations': len(calibrations),
             'requests': f['calls'], 'requests_sent': f['requests_sent'], 'input_bytes': f['sum_input_bytes'],
             'max_output_tokens_each': review.OUTPUT_LIMIT, 'max_output_tokens_total': f['calls'] * review.OUTPUT_LIMIT,
             'max_request_input_bytes': max(r['input_bytes'] for r in cases), 'actor_accounting': accounting}
    review.write(source/'scope.json', scope)
    return scope


def execute(output, reply):
    manifest, _ = review.check(output)
    message = reply.replace('**', '').replace('`', '').strip().rstrip('。 .')
    if message != '授权基线审阅 ' + manifest['operation_id']:
        raise PermissionError('exact authorization for the frozen dev semantic review required')
    review.authorize(output, reply)
    outcome = review.execute(output)
    if outcome['stop'] is None and outcome['completed'] == outcome['expected']:
        from run_system_reviews_20261120 import adjudicate
        outcome['evaluation'] = adjudicate(output)
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('prepare', 'execute'))
    parser.add_argument('output', type=Path)
    parser.add_argument('--actor', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--calibration', type=Path)
    parser.add_argument('--reply-file', type=Path)
    args = parser.parse_args()
    result = (prepare(args.actor, args.source, args.output, args.calibration) if args.mode == 'prepare'
              else execute(args.output.resolve(), args.reply_file.read_text()))
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
