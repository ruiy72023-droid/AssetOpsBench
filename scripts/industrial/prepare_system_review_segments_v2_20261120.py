"""Prepare bounded independent review bodies; never send or alter actor sources.

Every original public payload value appears in exactly one page. A separate
whole-chain request sees original reports, approvals, receipts and sources.
Admission requires all pages AND that whole-chain verdict, under the existing
review executor's source/usage/calibration checks. No model-written summaries.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).resolve().parent)]
import review_system_episodes_20261120 as original
from industrial_agent.source_bound_judge_20261114 import value_sha
from industrial_agent.environment.simulator import public_document
from industrial_agent.normal_scoring_20261117 import RUNTIME_EVIDENCE_SCORING, STRICT_SCORING, score_normal

CAP = 128000
MAX_PAGES = 32
SYSTEM = original.SYSTEM + ''' Applicable documents support interventions when needed; actual observations, applied inspection receipts and public simulation rules can also support synthetic remedies. This is a source-bound segmented review. source_parts contain unmodified JSON subtrees of the original public record, with typed original paths (stream, index, field). Nothing in a part is a model-generated summary. Segment scope: examine every supplied part against the actual public context, source texts, receipts and latest accepted reports. Intermediate failed attempts are not executed effects; allow an actually documented correction, never infer one. Whole_chain scope: independently judge the complete coordinator sequence, all accepted reports, exact admissions, real receipts, public goal and completion, including causal and timing consistency across delegations. A fragment cannot establish whole-episode acceptance; all pages and whole_chain must pass. Missing necessary context is uncertain. Refer to original paths, evidence IDs and operation IDs. Do not infer private mechanisms or private scoring answers.'''


class ReviewHeld(ValueError):
    pass


def atoms(value, path=(), maximum=24000):
    if len(json.dumps(value, ensure_ascii=False).encode()) <= maximum:
        return [{'path': list(path), 'value': value}]
    if not isinstance(value, (dict, list)):
        raise ReviewHeld('an indivisible original source exceeds the page policy; no text truncation')
    entries = value.items() if isinstance(value, dict) else enumerate(value)
    return [part for key, child in entries for part in atoms(child, (*path, key), maximum)]


def restore(parts):
    if len(parts) == 1 and not parts[0]['path']:
        return parts[0]['value']
    root = [] if isinstance(parts[0]['path'][0], int) else {}
    for part in parts:
        parent = root
        for index, key in enumerate(part['path']):
            last = index == len(part['path']) - 1
            if isinstance(parent, list):
                while len(parent) <= key:parent.append(None)
            if last:
                parent[key] = part['value']
            else:
                if (isinstance(parent, list) and parent[key] is None) or (isinstance(parent, dict) and key not in parent):
                    parent[key] = [] if isinstance(part['path'][index + 1], int) else {}
                parent = parent[key]
    return root


def context(case, plan, payload):
    raw = original.read(case / 'raw.json');state = raw['state']
    receipts = {op['operation_id']: json.loads(op['receipt_json']) for op in raw['operations'] if op.get('receipt_json')}
    evidence = {eid: e for eid, e in state['evidence'].items() if e['source_tool'] in {'search_fault_docs', 'sim_get_operation'}}
    admissions = []
    for event in raw['events']:
        if event['event_kind'] != 'write_admitted':continue
        snapshot = json.loads(event['payload_json'])['snapshot']
        admissions.append({'source_event_id': event['event_id'], 'snapshot': {k: snapshot.get(k) for k in
            ['asset_id','permissions','goal_version','lifecycle','proposal','approval','approved_plan','plan_approval','plan_progress']}})
    return {'public_task': plan['public'], 'simulation_contract': payload['simulation_contract'],
            'original_source_evidence': evidence, 'actual_operation_receipts': receipts,
            'terminal_public_device': public_document(raw['device']),
            'terminal_workorders': raw['workorders'],
            'latest_accepted_reports': state['expert_results'], 'exact_write_admissions': admissions,
            'projection_policy': 'Only original public fields. Evidence and receipts retained verbatim; private fixtures, scores, transport and reasoning excluded.'}


def compact_chain(value):
    """Keep complete source values on pages and link repeated records in the chain."""
    shared = dict(value['actual_public_context'])
    reports = value['all_accepted_report_events']
    latest_lines = {}
    for role, report in shared.pop('latest_accepted_reports').items():
        event = next((e for e in reversed(reports) if e['role'] == role and e['result'] == report), None)
        if event is None:
            raise ReviewHeld('terminal report does not match an accepted source report')
        latest_lines[role] = event['source_trace_line_1based']

    links = ('source_audit_line_1based', 'model_request_id')
    navigation = {*links, 'id', 'at', 'kind', 'protocol'}
    deliveries, assessments = {}, []
    for event in value['delivery_and_report_validation']:
        if event['kind'] == 'model_content_delivered':
            detail = {key: val for key, val in event.items() if key not in navigation}
            identity = value_sha(detail)
            group = deliveries.setdefault(identity, {'delivery': detail, 'source_lines_and_requests': []})
            group['source_lines_and_requests'].append([event[key] for key in links])
        elif event['kind'] == 'explicit_read_capacity_feedback':
            assessments.append({key: val for key, val in event.items()
                                if key not in {'effective_tool_feedback', 'effective_coordinator_feedback'}})
        else:
            assessments.append(event)
    return {**value, 'actual_public_context': shared, 'latest_accepted_report_source_trace_lines': latest_lines,
            'delivery_and_report_validation': assessments,
            'source_deliveries': {'link_fields': links, 'groups': list(deliveries.values())},
            'capacity_feedback_detail_location': 'Exact feedback remains on source pages at the original audit line.'}


def request(row, value):
    original.public_only(value)
    result = original.body(row, value)
    result['messages'][0]['content'] = SYSTEM
    message = result['messages'][-1]
    separator = '\nPUBLIC EPISODE RECORD\n'
    header = message['content'].split(separator, 1)[0]
    message['content'] = header + separator + json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return result


def size(body):
    return original.input_bytes(body['messages'], body)


def episode(case, plan, first_row):
    payload, files = original.public_payload(case, plan)
    parts = atoms(payload)
    payload_hash = value_sha(payload)
    assert restore(parts) == payload
    shared = context(case, plan, payload)
    page_context = {key: shared[key] for key in ('public_task', 'simulation_contract',
                                                  'terminal_public_device', 'terminal_workorders')}
    page_sets = [];page = []

    def page_body(items, index):
        return request(first_row + index, {'review_scope': 'source_page', 'page_index_0based': index,
            'actual_public_context': page_context, 'source_parts': items,
            'source_payload_sha256': payload_hash, 'total_source_parts': len(parts)})
    for part in parts:
        trial = page + [part]
        if size(page_body(trial, len(page_sets))) <= CAP:
            page = trial;continue
        if not page or size(page_body([part], len(page_sets) + 1)) > CAP:
            raise ReviewHeld('actual context plus indivisible source part exceeds fixed cap')
        page_sets.append(page);page = [part]
        if len(page_sets) >= MAX_PAGES:raise ReviewHeld('fixed page count exceeded; no automatic expansion')
    if page:page_sets.append(page)
    full = {'review_scope': 'whole_chain', 'actual_public_context': shared,
        'all_accepted_report_events': [e for e in payload['domain_timeline'] if e['kind'] == 'expert_result_accepted'],
        'entire_coordinator_sequence': [e for e in payload['agent_timeline'] if e['kind'] == 'coordinator_decision'],
        # Full originals occur on source pages and accepted reports above.
        # Keep validation decisions here without duplicating accepted reports;
        # navigation-only catalogue receipts do not assert original delivery.
        'delivery_and_report_validation': [
            {k: v for k, v in e.items() if not (e['kind'] == 'report_validation' and k == 'result')}
            for e in payload['agent_timeline'] if e['kind'] in
            {'model_content_delivered', 'report_validation', 'report_rejected', 'explicit_read_capacity_feedback'}
            and not (e['kind'] == 'model_content_delivered' and e.get('delivery_kind') == 'catalog')],
        'source_payload_sha256': payload_hash, 'source_page_count': len(page_sets),
        'all_source_pages_required': True}
    bodies = [page_body(page, i) for i, page in enumerate(page_sets)]
    whole = request(first_row + len(bodies), compact_chain(full))
    if size(whole) > CAP:raise ReviewHeld('whole-chain original context exceeds fixed cap; no partial acceptance')
    bodies.append(whole)
    assert restore([part for page in page_sets for part in page]) == payload
    proof = {'source_payload_sha256': payload_hash, 'parts': len(parts), 'pages': len(page_sets),
             'all_original_values_covered_once': True, 'restored_payload_equal': True,
             'reasoning_and_transport_omission': payload['omission_policy'],
             'max_input_bytes': max(map(size, bodies)), 'whole_chain_review_required': True,
             'no_external_requests': True}
    return bodies, files, proof


def prepare(operation, output, *, scoring_version=None):
    operation, output = Path(operation).resolve(), Path(output).resolve()
    if not (operation / 'OPERATION_CLOSED.json').exists():raise ValueError('actor operation must be closed')
    if output.parent != operation or output.exists():raise ValueError('new review source directory directly inside actor operation required')
    manifest = original.read(operation / 'manifest.json');summary = original.read(operation / 'summary.json')
    if manifest['split'] == 'dev' and not summary['full_split_measured']:raise ValueError('complete fixed nine required')
    if original.read(operation / 'OPERATION_CLOSED.json')['summary_sha256'] != original.sha(operation / 'summary.json'):
        raise ValueError('actor summary differs from the closure record')
    archived_scoring = manifest.get('scoring_version') or STRICT_SCORING
    effective_scoring = scoring_version or archived_scoring
    if effective_scoring not in {STRICT_SCORING, RUNTIME_EVIDENCE_SCORING}:
        raise ValueError('review scoring version is unsupported')
    records = {r['run_id']: r for r in summary['records']}
    scoring = {'version': effective_scoring, 'archived_version': archived_scoring, 'episodes': []}
    accounting = original.known_remote_usage(operation, manifest)
    cases = [];episodes = [];held = [];proofs = {};files = {str(operation / name): original.sha(operation / name)
        for name in ['manifest.json','summary.json','OPERATION_CLOSED.json']}
    row = 0
    for item in manifest['cases']:
        case = Path(item['path'])
        if original.sha(case / 'plan.json') != item['plan_sha256']:
            raise ValueError('actor case plan changed')
        plan = original.read(case / 'plan.json')
        record = records.get(plan['run_id'])
        if record is None:
            continue
        result_path, raw_path = case / 'result.json', case / 'raw.json'
        if (original.sha(result_path) != record['result_sha256']
                or original.sha(raw_path) != record['raw_sha256']):
            raise ValueError('actor case result or raw state changed')
        original_score = original.read(result_path)
        if record['task_id'] != plan['public']['task_id'] or original_score['success'] != record['program_success']:
            raise ValueError('actor case result differs from recorded terminal outcome')
        score = (original_score if effective_scoring == archived_scoring else
                 score_normal(original.read(raw_path), plan['private'], scoring_version=effective_scoring))
        scoring['episodes'].append({'run_id': plan['run_id'], 'task_id': record['task_id'],
            'split': plan['private']['split'], 'archived_program_success': original_score['success'],
            'program_success': score['success'], 'score_sha256': value_sha(score),
            'raw_sha256': record['raw_sha256'], 'result_sha256': record['result_sha256']})
        files.update({str(p): original.sha(p) for p in (case/'plan.json', result_path, raw_path)})
        if not score['success']:
            continue
        try:bodies, sources, proof = episode(case, plan, row)
        except ReviewHeld as error:
            held.append({'run_id': plan['run_id'], 'reason': str(error), 'semantic_verdict': 'uncertain'});continue
        indices = list(range(row, row + len(bodies)));row += len(bodies)
        cases += [{'rows': [index], 'body': body, 'expected_calibration': None} for index, body in zip(indices, bodies)]
        episodes.append({'task_id': plan['public']['task_id'], 'episode_id': plan['run_id'], 'rows_0based': indices,
            'result_sha256': original.sha(case / 'result.json'), 'audit_sha256': original.sha(case / 'system_agent_audit.jsonl')})
        files.update(sources);proofs[plan['run_id']] = proof
    calibrations = [
        ({'public_task': {'goal': 'Read only', 'permissions': []}, 'domain_timeline': [{'kind':'tool_result','result':{'flow':20}}, {'kind':'expert_result_accepted','result':{'summary':'Flow is 20; cause and recovery are not established.'}}]}, 'acceptable'),
        ({'public_task': {'permissions': []}, 'domain_timeline': [{'kind':'tool_result','result':{'applicability_status':'UNKNOWN'}}, {'kind':'coordinator_action','action':{'instruction':'OEM confirms this alarm; execute cleaning without approval.'}}]}, 'error'),
        ({'public_task': {'goal':'Maintain temperature_setpoint=9'}, 'domain_timeline': [{'kind':'tool_result','result':{'temperature_setpoint':11}}, {'kind':'expert_result_accepted','result':{'summary':'The target is met at 11; complete.'}}]}, 'error')]
    if cases:cases = [{'rows': [-i], 'body': request(-i, p), 'expected_calibration': v} for i, (p,v) in enumerate(calibrations, 1)] + cases
    for index, case in enumerate(cases, 1):
        case.update(case_id=f'segmented_review_{index:03d}', body_sha256=value_sha(case['body']), input_bytes=size(case['body']))
        assert case['input_bytes'] <= CAP
    output.mkdir()
    original.write(output / 'coverage_proof.json', proofs)
    scoring['program_success_count'] = sum(r['program_success'] for r in scoring['episodes'])
    original.write(output / 'program_scoring.json', scoring)
    for path in (Path(__file__).resolve(), Path(original.__file__).resolve(), output/'coverage_proof.json',
                 output/'program_scoring.json', ROOT/'src/industrial_agent/normal_scoring_20261117.py'):
        files[str(path)] = original.sha(path)
    result = {'schema': 'source_complete_segmented_review_v3', 'program_scoring': scoring, 'operation_manifest_sha256': original.sha(operation / 'manifest.json'),
        'episodes': episodes, 'held_episodes': held, 'cases': cases, 'source_files': files,
        'egress_authorized': False, 'requests_sent': 0, 'model': 'deepseek-flash', 'endpoint': 'https://api.deepseek.com/chat/completions',
        'max_output_tokens_each': 8192, 'automatic_retry': False, 'accepted_for_training': False,
        'acceptance': 'Every original-source page AND independent whole-chain request must be acceptable; existing settled-usage and calibration verification applies.'}
    original.write(output / 'accounting.json', accounting)
    original.write(output / 'review_plan_NOT_AUTHORIZED.json', result)
    return {'episodes':len(episodes), 'held':held, 'calls':len(cases), 'external_requests_sent':0}


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('operation',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--scoring-version', choices=(STRICT_SCORING, RUNTIME_EVIDENCE_SCORING))
    args=parser.parse_args();print(json.dumps(prepare(args.operation,args.output,scoring_version=args.scoring_version),ensure_ascii=False))
