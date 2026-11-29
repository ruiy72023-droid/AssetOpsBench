"""Prepare independent review of a closed teacher collection without external calls."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import continue_system_reviews_20261127 as records
import finish_teacher_review_20261128 as pagination
import prepare_system_review_segments_v2_20261120 as segments
import run_system_review_16k_20261128 as executor


def episode(case: Path, plan: dict, first_row: int):
    payload, files = segments.original.public_payload(case, plan)
    parts = segments.atoms(payload)
    if segments.restore(parts) != payload:
        raise ValueError('public source reconstruction failed')
    source_hash = segments.value_sha(payload)
    context = segments.context(case, plan, payload)
    page_context = {key: context[key] for key in ('public_task', 'simulation_contract',
                                                  'terminal_public_device', 'terminal_workorders')}
    seed_page = {'review_scope': 'source_page', 'actual_public_context': page_context,
                 'source_parts': parts, 'source_payload_sha256': source_hash,
                 'total_source_parts': len(parts)}
    seed_body = segments.request(first_row, seed_page)
    try:
        pages, next_row = pagination.source_pages({'rows': [first_row], 'body': seed_body},
                                                   context, first_row + 1)
    except ValueError as error:
        if str(error) != 'original source part does not fit with the approval context':
            raise
        raise segments.ReviewHeld(str(error)) from error
    full = {
        'review_scope': 'whole_chain', 'actual_public_context': context,
        'all_accepted_report_events': [
            event for event in payload['domain_timeline'] if event['kind'] == 'expert_result_accepted'],
        'entire_coordinator_sequence': [
            event for event in payload['agent_timeline'] if event['kind'] == 'coordinator_decision'],
        'workorder_handoff_and_finish': [event for event in payload['agent_timeline']
                                        if event['kind'] in {'workorder_handoff_verified', 'maintenance_finished'}],
        'delivery_and_report_validation': [
            {key: value for key, value in event.items() if not (event['kind'] == 'report_validation' and key == 'result')}
            for event in payload['agent_timeline']
            if event['kind'] in {'model_content_delivered', 'report_validation', 'report_rejected', 'explicit_read_capacity_feedback'}
            and not (event['kind'] == 'model_content_delivered' and event.get('delivery_kind') == 'catalog')],
        'source_payload_sha256': source_hash, 'source_page_count': len(pages), 'all_source_pages_required': True,
    }
    whole_body = segments.request(next_row, segments.compact_chain(full))
    whole_body['max_tokens'] = executor.OUTPUT_LIMIT
    whole = pagination.freeze_case({}, whole_body, next_row, f'whole_chain_{next_row:03d}')
    if whole['input_bytes'] > segments.CAP:
        raise segments.ReviewHeld('whole-chain evidence exceeds the exact input cap')
    work = pages + [whole]
    for item in work:
        item['expected_calibration'] = None
        segments.original.public_only(records.decode_case(item))
    proof = {'source_payload_sha256': source_hash, 'source_pages': len(pages), 'source_parts': len(parts),
             'max_page_input_bytes': max(p['input_bytes'] for p in pages),
             'whole_chain_input_bytes': whole['input_bytes'], 'source_payload_restored': True,
             'all_source_pages_and_whole_chain_required': True}
    return work, files, proof


def prepare(operation: Path, source: Path, execution: Path):
    operation, source, execution = (path.resolve() for path in (operation, source, execution))
    if source.parent != operation or execution.parent != operation or source.exists() or execution.exists():
        raise ValueError('prepare new directories inside the closed operation')
    read, sha = executor.read, executor.sha
    actor_manifest = operation/'manifest.json'
    summary_path = operation/'summary.json'
    closure_path = operation/'OPERATION_CLOSED.json'
    manifest, summary, closure = (read(path) for path in (actor_manifest, summary_path, closure_path))
    if (manifest['split'] != 'collection' or manifest['coordinator'] != 'teacher'
            or closure['summary_sha256'] != sha(summary_path)):
        raise ValueError('operation is not a valid closed teacher collection')
    if len(manifest['cases']) != summary['expected_n'] or len(summary['records']) != summary['n']:
        raise ValueError('teacher collection coverage is inconsistent')
    accounting = segments.original.known_remote_usage(operation, manifest)
    records_by_run = {record['run_id']: record for record in summary['records']}
    if len(records_by_run) != summary['n']:
        raise ValueError('duplicate recorded run')
    if sum(r['program_success'] for r in records_by_run.values()) != summary['program_success_count']:
        raise ValueError('program success count differs from source records')

    cases, prepared, held, proofs = [], [], [], {}
    files = {str(path): sha(path) for path in (actor_manifest, summary_path, closure_path)}
    first_row = 0
    for item in manifest['cases']:
        case = Path(item['path'])
        plan_path = case/'plan.json'
        if sha(plan_path) != item['plan_sha256']:
            raise ValueError('frozen actor case plan changed')
        plan = read(plan_path)
        record = records_by_run.get(plan['run_id'])
        if record is None:
            continue
        result_path, raw_path = case/'result.json', case/'raw.json'
        if sha(result_path) != record['result_sha256'] or sha(raw_path) != record['raw_sha256']:
            raise ValueError('recorded actor case result or raw source changed')
        result = read(result_path)
        if result['success'] != record['program_success'] or record['task_id'] != plan['public']['task_id']:
            raise ValueError('recorded actor case does not match its score or task ID')
        if not result['success']:
            continue
        try:
            rows, references, proof = episode(case, plan, first_row)
        except segments.ReviewHeld as error:
            held.append({'run_id': record['run_id'], 'task_id': record['task_id'], 'reason': str(error)})
            continue
        except ValueError as error:
            if str(error) != 'admitted whole episode requires complete original model responses':
                raise
            held.append({'run_id': record['run_id'], 'task_id': record['task_id'], 'reason': str(error)})
            continue
        ids = [row['rows'][0] for row in rows]
        if ids != list(range(first_row, first_row + len(ids))):
            raise ValueError('review rows are not complete and ordered')
        first_row += len(rows)
        cases.extend(rows)
        files.update(references)
        proofs[record['run_id']] = proof
        prepared.append({'episode_id': record['run_id'], 'task_id': record['task_id'],
                         'rows_0based': ids, 'result_sha256': record['result_sha256'],
                         'audit_sha256': sha(case/'system_agent_audit.jsonl')})

    source.mkdir()
    scope = {'actor_operation_id': manifest['operation_id'], 'actor_manifest_sha256': sha(actor_manifest),
             'attempted': summary['n'], 'expected': summary['expected_n'], 'unstarted': summary['unstarted_count'],
             'program_passed': summary['program_success_count'], 'prepared_episodes': len(prepared),
             'held_episodes': held, 'verified_actor_api_calls': accounting['calls'],
             'verified_actor_tokens': accounting['actual_tokens'], 'review_requests_sent': 0}
    proof_path = source/'coverage_proof.json'
    executor.write(proof_path, proofs)
    for path in (Path(__file__).resolve(), proof_path, Path(records.__file__), Path(pagination.__file__),
                 Path(segments.__file__), Path(segments.original.__file__)):
        files[str(path)] = sha(path)
    if cases:
        pending = source/'review_plan_NOT_AUTHORIZED.json'
        executor.write(pending, {'schema': 'source_complete_small_page_collection_review_20261128',
                                'operation_manifest_sha256': sha(actor_manifest), 'episodes': prepared,
                                'held_episodes': held, 'cases': cases, 'source_files': files,
                                'egress_authorized': False, 'requests_sent': 0,
                                'model': 'deepseek-flash', 'endpoint': executor.ENDPOINT,
                                'max_output_tokens_each': executor.OUTPUT_LIMIT,
                                'automatic_retry': False, 'accepted_for_training': False})
        frozen = executor.freeze(pending, execution)
        scope.update(review_operation_id=frozen['operation_id'], review_request_count=frozen['calls'],
                     review_input_bytes=frozen['sum_input_bytes'],
                     review_max_output_tokens=frozen['calls'] * executor.OUTPUT_LIMIT)
    executor.write(source/'scope.json', scope)
    return scope


def main():
    parser = argparse.ArgumentParser()
    for name in ('operation', 'source', 'execution'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.operation, args.source, args.execution), ensure_ascii=False))


if __name__ == '__main__':
    main()
