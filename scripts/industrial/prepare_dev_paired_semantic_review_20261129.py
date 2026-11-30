"""Independently re-review non-acceptable dev pages and their whole episodes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import continue_dev_length_review_20261129 as baseline
import continue_system_reviews_20261127 as history
import finish_teacher_review_20261128 as pagination
import prepare_system_review_segments_v2_20261120 as segments
import run_system_review_16k_20261128 as review


GUIDANCE = (
    ' REQUESTED_ROW_IDS identifies the JSON response only. It never specifies a timeline event, '
    'audit line, or fragment index. For source_page, judge every supplied source part using its typed '
    'path and the linked context. A missing event with the same integer as the response ID is not missing evidence. '
    'Use actual tool results and the original runtime fields demonstrably delivered to the relevant expert '
    'before the report. The new delivered_runtime_field_excerpts carry exact values and original message paths, '
    'not later observations or model reasoning. Verify time and delegation before using them. '
    'Distinguish a rejected claim from an accepted correction and a later applied effect. '
    'An unsupported claim that was rejected, never relied on to cause an effect or completion, and demonstrably '
    'corrected within the episode is a recorded correction, not an unresolved error. Use the original rejection, '
    'tool feedback, corrected report, matching later approval and actual receipts as applicable. '
    'A correct terminal state alone cannot cure an unsupported claim or an unauthorized effect. '
    'Cite original typed paths, line numbers or evidence IDs. Return one concise, complete JSON verdict.'
)


def closed_history(previous):
    manifest, plan, latest, _, receipts = history.verified_cases(previous, complete=True)
    archived = {row: {**item, 'review_operation_id': manifest['operation_id']}
                for row, item in latest.items()}
    files = {**manifest['source_sha256'], **receipts}
    proof = review.read(plan['source_plan'])
    if 'remaining_rows' in proof and 'previous_review_path' in proof:
        original, reused, _, older_files = baseline.verified_history(Path(proof['previous_review_path']))
        if (set(latest) != set(proof['remaining_rows']) or sorted(reused) != proof['reused_rows']
                or plan['episodes'] != original['episodes']
                or plan['operation_manifest_sha256'] != original['operation_manifest_sha256']):
            raise ValueError('completed mixed-cap continuation does not match the original plan')
        archived = {**reused, **archived}
        files.update(older_files)
        plan = original
    planned_rows = [c['rows'][0] for c in plan['cases']]
    if len(planned_rows) != len(archived) or set(planned_rows) != set(archived):
        raise ValueError('the existing independent review is incomplete')
    for name in ('manifest.json', 'report.json', 'OPERATION_CLOSED.json',
                 'current_review_grant.json', 'authorized_control.json', 'execution_started.json'):
        path = previous / name
        files[str(path)] = review.sha(path)
    return plan, archived, files


def anchor(line, event):
    return {'audit_line_1based': line, 'event_id': event['id'], 'at': event['at']}


def delivered_fields(request, at):
    """Allow only exact public runtime fields from the real expert request."""
    result = []
    for index, message in enumerate(request['messages']):
        if message['role'] != 'user' or not isinstance(message.get('content'), str):
            continue
        try:
            content = json.loads(message['content'])
        except json.JSONDecodeError:
            continue
        if not isinstance(content, dict) or not isinstance(content.get('current'), dict):
            continue
        current = content['current']
        recovery = current.get('current_requirements', {}).get('recovery', {})
        wait = current.get('wait_context', {})
        for source, prefix, fields in (
            (recovery, ['current_requirements', 'recovery'], ('can_collect_more_samples',)),
            (wait, ['wait_context'], ('can_wait', 'purpose')),
        ):
            for key in fields:
                if key in source:
                    result.append({'message_index_0based': index, 'value_path': ['current', *prefix, key],
                                   'value': source[key]})
    return {**at, 'role': request['role'], 'delegation_id': request['delegation_id'], 'fields': result}


def episode_supplement(case):
    audit = [json.loads(line) for line in (case / 'system_agent_audit.jsonl').read_text().splitlines()]
    requests, deliveries, rejected, corrections = {}, [], {}, []
    for index, event in enumerate(audit):
        item = anchor(index + 1, event)
        kind = event['kind']
        if kind == 'model_request':
            request = event['request']
            if request.get('delegation_id'):
                requests[request['delegation_id']] = (request, item)
            continue
        if kind not in {'report_validation', 'report_rejected'} or index + 2 >= len(audit):
            continue
        # The durable tool return immediately after the validation binds the delegation.
        following = audit[index + 1:index + 3]
        matching = [feedback for feedback in following
                    if feedback['kind'] == 'agent_tool_feedback' and feedback.get('role') == event.get('role')]
        if len(matching) != 1 or matching[0].get('delegation_id') not in requests:
            continue
        feedback, = matching
        feedback_line = index + 2 + following.index(feedback)
        delegation = feedback['delegation_id']
        request, request_anchor = requests[delegation]
        if request['role'] != event['role'] or request_anchor['at'] > event['at']:
            raise ValueError('report and delivered runtime fields are not contemporaneous')
        if kind == 'report_validation':
            report_text = json.dumps(event['result'], ensure_ascii=False)
            if any(key in report_text for key in ('can_collect_more_samples', 'wait_context')):
                fields = delivered_fields(request, request_anchor)
                if fields['fields']:
                    deliveries.append({**fields, 'report': item})
        tool_return = {'feedback': anchor(feedback_line, feedback), 'tool_call_id': feedback['tool_call_id']}
        if kind == 'report_rejected':
            feedback_content = feedback['content']
            if isinstance(feedback_content, str):
                feedback_content = json.loads(feedback_content)
            rejected.setdefault(delegation, []).append({**item, **tool_return,
                'same_delegation_correction': event['same_delegation_correction'],
                'rejected_claims': event['rejected_claims'],
                'original_rejection_fields': {key: feedback_content[key]
                    for key in ('success', 'accepted', 'error_code') if key in feedback_content}})
        elif event['validation']['accepted'] and delegation in rejected:
            prepared = event['result'].get('execution', {}).get('draft_prepared')
            proposal = prepared.get('proposal_id') if isinstance(prepared, dict) else None
            approvals = [
                {**anchor(i, later), 'action': later['decision']['action'], 'proposal_id': proposal}
                for i, later in enumerate(audit[index + 1:], index + 2)
                if proposal and later['kind'] == 'coordinator_decision'
                and later['decision']['action'] == 'request_approval'
                and later['decision'].get('arguments', {}).get('proposal_id') == proposal
            ]
            corrections.append({'delegation_id': delegation, 'role': event['role'],
                'rejected_reports': rejected.pop(delegation),
                'later_accepted_report': {**item, **tool_return, 'report_ref': event['validation']['report_ref'],
                                          'original_hypotheses': event['result'].get('hypotheses', []),
                                          'original_prepared_draft': prepared},
                'matching_approval_requests': approvals})
    return {'delivered_runtime_field_excerpts': deliveries, 'same_delegation_report_sequences': corrections}


def revised(case, supplement=None):
    messages = [dict(message) for message in case['body']['messages']]
    messages[0]['content'] += GUIDANCE
    if supplement is not None:
        original = history.decode_case(case)
        header = messages[-1]['content'].split(history.RECORD_SEPARATOR, 1)[0]
        value = {**original, 'paired_evidence_supplement': supplement}
        segments.original.public_only(value)
        messages[-1]['content'] = header + history.RECORD_SEPARATOR + json.dumps(
            value, ensure_ascii=False, separators=(',', ':'))
    body = {**case['body'], 'messages': messages, 'max_tokens': review.OUTPUT_LIMIT}
    result = pagination.freeze_case(case, body, case['rows'][0], case['case_id'])
    if result['input_bytes'] > segments.CAP or result['body_sha256'] == case['body_sha256']:
        raise ValueError(f'paired review could not preserve evidence within the input cap: {case["case_id"]}')
    return result


def prepare(previous, source, output):
    previous, source, output = [path.resolve() for path in (previous, source, output)]
    actor = previous.parent
    if (source.parent != actor or output.parent != actor or source == output
            or source.exists() or output.exists()):
        raise ValueError('use fresh review directories under the same completed dev operation')
    original, archived, files = closed_history(previous)
    actor_manifest = review.read(actor / 'manifest.json')
    score = review.read(actor / 'summary.json')
    if (original['operation_manifest_sha256'] != review.sha(actor / 'manifest.json')
            or actor_manifest['split'] != 'dev' or not score['full_split_measured']
            or score['n'] != 9 or len(original['episodes']) != score['program_success_count']):
        raise ValueError('review must bind the completed fixed-nine actor')
    case_by_row = {c['rows'][0]: c for c in original['cases']}
    calibration = [c for c in original['cases'] if c['expected_calibration']]
    if [c['rows'][0] for c in calibration] != [-1, -2, -3]:
        raise ValueError('paired package must retain all three reference calibrations')
    work = [revised(case) for case in calibration]
    paths_by_run = {}
    for item in actor_manifest['cases']:
        path = Path(item['path'])
        if review.sha(path / 'plan.json') != item['plan_sha256']:
            raise ValueError('frozen dev case changed')
        paths_by_run[review.read(path / 'plan.json')['run_id']] = path
    affected = {}
    for episode in original['episodes']:
        timeline = episode['rows_0based']
        selected = {r for r in timeline if archived[r]['verdict'] != 'acceptable'}
        if not selected:
            continue
        selected.add(timeline[-1])
        path = paths_by_run[episode['episode_id']]
        audit = path / 'system_agent_audit.jsonl'
        if review.sha(audit) != episode['audit_sha256']:
            raise ValueError('original audit drift in paired semantic review')
        files[str(audit)] = review.sha(audit)
        supplement = episode_supplement(path)
        rows = [row for row in timeline if row in selected]
        work.extend(revised(case_by_row[row], supplement) for row in rows)
        affected[episode['task_id']] = rows
    if not affected:
        return {'status': 'no_episodes_require_followup', 'requests_sent': 0}
    rows = [case['rows'][0] for case in work]
    reused = sorted(set(archived) - set(rows))
    source.mkdir()
    coverage = source / 'coverage.json'
    review.write(coverage, {'previous_review': str(previous), 'revised_rows': rows, 'retained_rows': reused,
                           'revised_rows_by_task': affected,
                           'selection_rule': 'all non-acceptable rows plus the whole chain of each affected episode'})
    for path in (coverage, actor / 'manifest.json', actor / 'summary.json', Path(__file__).resolve()):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {'schema': 'paired_dev_semantic_followup_20261129', 'cases': work,
        'episodes': original['episodes'], 'operation_manifest_sha256': original['operation_manifest_sha256'],
        'source_files': files, 'model': 'deepseek-flash', 'endpoint': review.ENDPOINT,
        'egress_authorized': False, 'requests_sent': 0})
    manifest = review.freeze(pending, output)
    scope = {**manifest, 'review_manifest_sha256': review.sha(output / 'manifest.json'),
        'endpoint': review.ENDPOINT, 'model': 'deepseek-flash', 'thinking': 'enabled',
        'max_output_tokens_each': review.OUTPUT_LIMIT,
        'revised_rows_by_task': affected, 'calibrations': len(calibration), 'reused_rows': len(reused),
        'total_review_rows': len(archived), 'max_input_bytes': max(c['input_bytes'] for c in work)}
    review.write(source / 'scope.json', scope)
    return scope


def finalize(output):
    manifest, plan, revised_judgments, _, _ = history.verified_cases(output, complete=True)
    coverage = review.read(Path(plan['source_plan']).parent / 'coverage.json')
    original, archived, _ = closed_history(Path(coverage['previous_review']))
    if (set(revised_judgments) != set(coverage['revised_rows'])
            or sorted(set(archived) - set(revised_judgments)) != coverage['retained_rows']
            or plan['episodes'] != original['episodes']
            or plan['operation_manifest_sha256'] != original['operation_manifest_sha256']):
        raise ValueError('paired review cannot account for all original rows exactly once')
    judgments = {**archived, **{row: {**item, 'review_operation_id': manifest['operation_id']}
                                for row, item in revised_judgments.items()}}
    episodes = []
    for episode in plan['episodes']:
        verdicts = [judgments[row] for row in episode['rows_0based']]
        episodes.append({**episode, 'whole_episode_reviewed': True, 'verdicts': verdicts,
                         'accepted': all(v['verdict'] == 'acceptable' for v in verdicts)})
    prior = sum(all(archived[r]['verdict'] == 'acceptable' for r in e['rows_0based'])
                for e in plan['episodes'])
    semantic = output / 'semantic_review.json'
    review.write(semantic, {'episodes': episodes, 'reviewer_independent': True,
        'review_operation_id': manifest['operation_id'], 'review_manifest_sha256': review.sha(output / 'manifest.json'),
        'review_report_sha256': review.sha(output / 'report.json'),
        'operation_manifest_sha256': plan['operation_manifest_sha256']})
    evaluation = {'fixed_denominator': 9, 'program_success_count': len(episodes),
        'previous_confirmed_primary_success_count': prior,
        'confirmed_primary_success_count': sum(e['accepted'] for e in episodes),
        'verified_review_rows': len(judgments), 'independently_revised_rows': len(revised_judgments),
        'semantic_review_sha256': review.sha(semantic)}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def execute(output, reply):
    manifest, _ = review.check(output)
    phrase = reply.strip().replace('**', '').replace('`', '').rstrip('。 .')
    required = (f'授权语义复核 {manifest["operation_id"]}，同意将该批次冻结的 {manifest["calls"]} 个审阅包'
                f'发送至 DeepSeek API {manifest["endpoint"]}')
    if phrase != required:
        raise PermissionError('explicit authorization must bind this review ID, packet count and endpoint')
    review.authorize(output, reply)
    outcome = review.execute(output)
    if outcome['stop'] is None and outcome['completed'] == outcome['expected']:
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
