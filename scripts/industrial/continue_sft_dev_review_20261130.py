"""Resume the SFT dev semantic review from its verified closed prefix."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3

import continue_system_reviews_20261127 as history
import prepare_dev_paired_semantic_review_20261129 as paired
import run_system_review_16k_20261128 as review

ORIGINAL = 'system_review_03a6d7dccdea4ca9'
ACTOR = 'system_6fc0ccc5d49a45d7'
INTERRUPTED = 'page_086_part_10'
RESERVATION = '854260ebc92249aaaeaaf457c83d3e5d'
PREFIX = 98
TOTAL = 253
BASELINE = review.ROOT / ('artifacts/industrial/system_agents_20261120/'
                          'v4_completion_workorder_budget/base_dev9')


def journal(directory):
    return [json.loads(line) for line in (directory / 'review.api.jsonl').read_text().splitlines()]


def call_record(case, reservation_id):
    return {'case_id': case['case_id'], 'reservation_id': reservation_id,
            'body_sha256': case['body_sha256']}


def verify_journal(directory, manifest, plan, attempts, recovered_count):
    report = review.read(directory / 'report.json')
    paths = [directory / name for name in (
        'manifest.json', 'report.json', 'review.api.jsonl', 'OPERATION_CLOSED.json',
        'execution_started.json', 'current_review_grant.json', 'authorized_control.json',
        'authorized_control_identity.json')]
    grant = review.read(directory / 'current_review_grant.json')
    cfg = review.read(directory / 'authorized_control.json')
    expected = [call_record(case, result['reservation_id']) for case, result in
                zip(plan['cases'][:recovered_count], report['results'], strict=True)]
    if attempts != recovered_count:
        expected.append(call_record(plan['cases'][recovered_count], RESERVATION))
    seen = journal(directory)
    if (seen != expected or len(seen) != attempts
            or len({entry['reservation_id'] for entry in seen}) != attempts
            or grant['operation_id'] != manifest['operation_id']
            or grant['manifest_sha256'] != review.sha(directory / 'manifest.json')
            or grant['user_authorized'] is not True or grant['calls'] != len(plan['cases'])
            or cfg['batch_id'] != manifest['operation_id']
            or review.sha(directory / 'authorized_control.json') !=
            review.read(directory / 'authorized_control_identity.json')['sha256']):
        raise ValueError('call journal or grant does not bind the exact attempted prefix')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as ledger:
        ledger_calls = set(ledger.execute(
            'SELECT a.reservation_id,r.reserved,a.model,p.plan,p.case_id '
            'FROM operation_accounting a JOIN reservations r ON r.id=a.reservation_id '
            'JOIN contract_probe_attempts p ON p.reservation_id=a.reservation_id '
            'WHERE a.operation_id=? AND r.batch=?',
            (manifest['operation_id'], manifest['operation_id'])))
        case_by_id = {c['case_id']: c for c in plan['cases']}
        digest = review.value_sha(plan)
        expected_ledger = {
            (c['reservation_id'], case_by_id[c['case_id']]['input_bytes']
             + case_by_id[c['case_id']]['body']['max_tokens'], manifest['model'], digest, c['case_id'])
            for c in seen}
        accounting_count, = ledger.execute(
            'SELECT count(*) FROM operation_accounting WHERE operation_id=?',
            (manifest['operation_id'],)).fetchone()
        if ledger_calls != expected_ledger or accounting_count != attempts:
            raise ValueError('ledger and durable request journal disagree')
    return {str(path): review.sha(path) for path in paths}


def check_coverage(plan):
    cases = plan['cases']
    rows = [case['rows'][0] for case in cases]
    episode_rows = [row for episode in plan['episodes'] for row in episode['rows_0based']]
    if (len(cases) != TOTAL or len({c['case_id'] for c in cases}) != TOTAL
            or len({c['body_sha256'] for c in cases}) != TOTAL
            or any(len(case['rows']) != 1 for case in cases)
            or [c['rows'][0] for c in cases if c['expected_calibration']] != [-1, -2, -3]
            or rows != [-1, -2, -3, *range(TOTAL - 3)] or episode_rows != rows[3:]
            or len(plan['episodes']) != 9):
        raise ValueError('original source page, whole-chain or calibration coverage is incomplete')


def prepare(previous, source, output):
    previous, source, output = [p.resolve() for p in (previous, source, output)]
    if source.parent != previous.parent or output.parent != previous.parent or source == output:
        raise ValueError('continuation must belong to the same dev operation')
    manifest, plan, reused, failures, receipts = history.verified_cases(previous)
    check_coverage(plan)
    if (manifest['operation_id'] != ORIGINAL or failures or len(reused) != PREFIX
            or plan['cases'][PREFIX]['case_id'] != INTERRUPTED):
        raise ValueError('unexpected review prefix')
    proof_path = previous / (INTERRUPTED + '_reconciliation_20261130.json')
    proof = review.read(proof_path)
    cfg = review.read(previous / 'authorized_control.json')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as ledger:
        final = ledger.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?',
                               (RESERVATION,)).fetchone()
        other_inflight = ledger.execute(
            "SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]
    if (proof['operation_id'] != ORIGINAL or proof['reservation_id'] != RESERVATION
            or proof['body_sha256'] != plan['cases'][PREFIX]['body_sha256']
            or proof['judgment_recovered'] or proof['actual_usage'] is not None or other_inflight
            or final != (ORIGINAL, proof['retained_reservation_units'], None, 'unknown_response')):
        raise ValueError('interrupted request must have durable unknown-usage settlement')
    actor = previous.parent
    actor_manifest = review.read(actor / 'manifest.json')
    summary = review.read(actor / 'summary.json')
    if (actor_manifest['operation_id'] != ACTOR or actor_manifest['split'] != 'dev'
            or plan['operation_manifest_sha256'] != review.sha(actor / 'manifest.json')
            or review.read(actor / 'OPERATION_CLOSED.json')['summary_sha256'] != review.sha(actor / 'summary.json')
            or not summary['full_split_measured'] or summary['n'] != 9 or summary['program_success_count'] != 9
            or {e['task_id'] for e in plan['episodes']} != {r['task_id'] for r in summary['records']}):
        raise ValueError('review does not cover the completed fixed-nine SFT actor')

    files = {**manifest['source_sha256'], **receipts,
             **verify_journal(previous, manifest, plan, PREFIX + 1, PREFIX), **proof['sha256']}
    source.mkdir()
    prefix_path = source / 'verified_prefix.json'
    suffix = plan['cases'][PREFIX:]
    report = review.read(previous / 'report.json')
    verified_prefix = {
        'operation_id': ORIGINAL, 'reconciliation': str(proof_path),
        'reused_results': list(reused.values()),
        'known_prompt_tokens': sum(r['usage']['prompt_tokens'] for r in report['results']),
        'known_completion_tokens': sum(r['usage']['completion_tokens'] for r in report['results']),
        'original_order': [c['case_id'] for c in plan['cases']],
        'remaining_cases': [{'case_id': c['case_id'], 'rows': c['rows'], 'body_sha256': c['body_sha256']}
                            for c in suffix],
    }
    review.write(prefix_path, verified_prefix)
    for path in (proof_path, prefix_path, Path(__file__).resolve(), Path(history.__file__).resolve(),
                 Path(paired.__file__).resolve()):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    review.write(pending, {'schema': 'sft_dev_semantic_continuation_20261130',
                           'operation_manifest_sha256': plan['operation_manifest_sha256'],
                           'episodes': plan['episodes'], 'cases': suffix, 'source_files': files,
                           'model': manifest['model'], 'endpoint': manifest['endpoint'],
                           'egress_authorized': False, 'requests_sent': 0, 'automatic_retry': False})
    frozen = review.freeze(pending, output)
    frozen.update(reused=PREFIX, total=TOTAL, first_case=suffix[0]['case_id'],
                  last_case=suffix[-1]['case_id'], originally_unsent=len(suffix) - 1,
                  original_attempt_repeated=INTERRUPTED, output=str(output),
                  max_output_tokens_total=len(suffix) * review.OUTPUT_LIMIT,
                  verified_prefix_verdicts=dict(Counter(v['verdict'] for v in reused.values())),
                  review_manifest_sha256=review.sha(output / 'manifest.json'))
    review.write(source / 'scope.json', frozen)
    return frozen


def baseline_evaluation():
    directory = BASELINE / 'paired_semantic_review_execution_20261129'
    evaluation = review.read(directory / 'evaluation.json')
    semantic_path = directory / 'semantic_review.json'
    semantic = review.read(semantic_path)
    summary = review.read(BASELINE / 'summary.json')
    if (review.sha(semantic_path) != evaluation['semantic_review_sha256']
            or semantic['operation_manifest_sha256'] != review.sha(BASELINE / 'manifest.json')
            or semantic['review_manifest_sha256'] != review.sha(directory / 'manifest.json')
            or semantic['review_report_sha256'] != review.sha(directory / 'report.json')
            or not summary['full_split_measured'] or summary['n'] != 9
            or summary['program_success_count'] != 5 or evaluation['program_success_count'] != 5
            or evaluation['confirmed_primary_success_count'] != 5):
        raise ValueError('the archived paired baseline result changed')
    accepted = {e['task_id'] for e in semantic['episodes'] if e['accepted']}
    scores = {r['task_id']: {'program_passed': r['program_success'],
                            'semantic_passed': r['task_id'] in accepted} for r in summary['records']}
    if {k for k, v in scores.items() if v['program_passed']} != accepted or len(accepted) != 5:
        raise ValueError('the baseline task-level results differ from the archived 5/9')
    return scores, {'operation_id': review.read(BASELINE / 'manifest.json')['operation_id'],
                    'paired_semantic_review_sha256': review.sha(semantic_path),
                    'evaluation_path': str(directory / 'evaluation.json')}


def finalize(output, adjudication=None):
    manifest, plan, latest, failures, _ = history.verified_cases(output, complete=True)
    verify_journal(output, manifest, plan, len(plan['cases']), len(plan['cases']))
    prefix = review.read(Path(plan['source_plan']).parent / 'verified_prefix.json')
    reused = {v['row']: v for v in prefix['reused_results']}
    if (failures or set(latest) & set(reused) or len(reused) != PREFIX
            or [dict(case_id=c['case_id'], rows=c['rows'], body_sha256=c['body_sha256'])
                for c in plan['cases']] != prefix['remaining_cases']
            or set(reused) | set(latest) != set(range(-3, TOTAL - 3))):
        raise ValueError('combined review must exactly cover all 253 original packages')
    all_verdicts = {row: {**v, 'review_operation_id': prefix['operation_id']} for row, v in reused.items()}
    all_verdicts.update({row: {**v, 'review_operation_id': manifest['operation_id']}
                         for row, v in latest.items()})
    by_run = {e['episode_id']: e for e in plan['episodes']}
    cases = {}
    for item in review.read(output.parent / 'manifest.json')['cases']:
        path = Path(item['path'])
        case = review.read(path / 'plan.json')
        episode = by_run[case['run_id']]
        if (review.sha(path / 'plan.json') != item['plan_sha256']
                or review.sha(path / 'system_agent_audit.jsonl') != episode['audit_sha256']
                or review.sha(path / 'result.json') != episode['result_sha256']):
            raise ValueError('trajectory source changed after freezing')
        cases[episode['episode_id']] = path

    flagged = {}
    for episode in plan['episodes']:
        rows = episode['rows_0based']
        bad = [row for row in rows if all_verdicts[row]['verdict'] != 'acceptable']
        if bad:
            path = cases[episode['episode_id']]
            flagged[episode['task_id']] = {'original_case_path': str(path), 'audit_sha256': episode['audit_sha256'],
                'whole_chain': all_verdicts[rows[-1]], 'flagged': [
                    {'package_id': prefix['original_order'][row + 3], **all_verdicts[row]} for row in bad],
                **paired.episode_supplement(path)}
    if flagged and adjudication is None:
        result = {'verified_packages': TOTAL, 'status': 'trajectory_adjudication_pending',
                  'flagged_trajectories': flagged, 'baseline_adjudication_guidance': paired.GUIDANCE}
        path = output / 'trajectory_adjudication_queue.json'
        if not path.exists():
            review.write(path, result)
        return {'verified_packages': TOTAL, 'status': result['status'], 'trajectory_adjudication_queue': str(path)}

    findings = {} if adjudication is None else review.read(adjudication)
    if set(findings) != set(flagged):
        raise ValueError('each flagged trajectory needs a source-bound adjudication')
    scores, baseline_proof = baseline_evaluation()
    episodes = []
    for e in plan['episodes']:
        task = e['task_id']
        verdicts = [all_verdicts[row] for row in e['rows_0based']]
        bad_rows = {item['row'] for item in flagged.get(task, {}).get('flagged', [])}
        decisions = findings.get(task, [])
        if ({item['row'] for item in decisions} != bad_rows or len(decisions) != len(bad_rows)
                or any(not item['reason'] or not item['evidence_refs']
                       or type(item['accepted']) is not bool for item in decisions)):
            raise ValueError(f'each flagged package in {task} needs a verdict and original evidence')
        episodes.append({**e, 'whole_episode_reviewed': True, 'accepted': all(d['accepted'] for d in decisions),
                         'verdicts': verdicts, 'source_adjudications': decisions,
                         'baseline': scores[task], 'sft_program_passed': True})
    semantic = output / 'semantic_review.json'
    review.write(semantic, {'operation_manifest_sha256': plan['operation_manifest_sha256'],
        'review_operation_id': manifest['operation_id'], 'previous_review_operation_id': ORIGINAL,
        'review_report_sha256': review.sha(output / 'report.json'), 'reviewer_independent': True,
        'reviewer_model': manifest['model'], 'baseline': baseline_proof,
        'baseline_adjudication_guidance': paired.GUIDANCE, 'episodes': episodes})
    accepted = sum(e['accepted'] for e in episodes)
    evaluation = {'fixed_denominator': 9, 'verified_review_packages': TOTAL, 'reused_packages': PREFIX,
                  'new_packages': len(latest), 'program_success_count': 9,
                  'confirmed_primary_success_count': accepted, 'primary_success_rate': accepted / 9,
                  'baseline_program_success_count': 5, 'baseline_semantic_success_count': 5,
                  'program_difference': 4, 'semantic_difference': accepted - 5,
                  'semantic_review_sha256': review.sha(semantic),
                  'episodes': [{'task_id': e['task_id'], 'baseline': e['baseline'], 'sft_program_passed': True,
                                'sft_semantic_passed': e['accepted']} for e in episodes]}
    review.write(output / 'evaluation.json', evaluation)
    return evaluation


def execute(output, actual_user_reply):
    manifest, plan = review.check(output)
    scope = review.read(Path(plan['source_plan']).parent / 'scope.json')
    if (manifest['operation_id'] != scope['operation_id'] or manifest['calls'] != TOTAL - PREFIX
            or review.sha(output / 'manifest.json') != scope['review_manifest_sha256']
            or plan['cases'][0]['case_id'] != INTERRUPTED):
        raise ValueError('unexpected continuation scope')
    review.credential(manifest['model'])
    review.authorize(output, actual_user_reply)
    outcome = review.execute(output)
    if outcome['stop'] is None and outcome['completed'] == outcome['expected']:
        outcome['review'] = finalize(output)
    review.write(output / 'review_workflow.json', outcome)
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    prepare_command = commands.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        prepare_command.add_argument(name, type=Path)
    execute_command = commands.add_parser('execute')
    execute_command.add_argument('output', type=Path)
    execute_command.add_argument('--reply-file', type=Path, required=True)
    finalize_command = commands.add_parser('finalize')
    finalize_command.add_argument('output', type=Path)
    finalize_command.add_argument('--adjudication', type=Path)
    args = parser.parse_args()
    if args.mode == 'prepare':
        result = prepare(args.previous, args.source, args.output)
    elif args.mode == 'execute':
        result = execute(args.output.resolve(), args.reply_file.read_text())
    else:
        result = finalize(args.output.resolve(), args.adjudication)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
