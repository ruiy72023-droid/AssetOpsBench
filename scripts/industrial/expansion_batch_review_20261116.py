"""Source audit, exact-body review and coverage closure for the fixed campaign.

Every online review inherits the actual explicit reply, never a generated claim
of consent. No teacher retry, relabelled failure, or partial-episode admission.
"""
import argparse
import base64
import collections
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_expansion_campaign_20261116 as campaign
import run_expansion_granted_20261116 as authorization
import prepare_expansion_review_20261116 as source
import run_v21_remaining4_review_20261115 as reviewer
from review_diversity_semantics_v3_20261114 import validate
from industrial_agent.source_bound_judge_20261114 import value_sha

GRANT = campaign.OUT / 'explicit_user_egress_grant.json'


def write_once(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def configure(batch):
    if batch not in range(1, 8):
        raise ValueError('Unknown fixed batch')
    source.configure(batch)
    directory = source.OP
    reviewer.ID = campaign.OP_ID + '_review_batch_%02d' % batch
    reviewer.SOURCE = source.OUT / 'review_plan_NOT_AUTHORIZED.json'
    return directory, directory / 'deepseek_exact_review'


def check_review_consent(batch):
    grant = authorization.require_grant(GRANT, batch)
    review = grant.get('review_approved', {})
    if review.get('endpoint') != reviewer.ENDPOINT or review.get('model') != 'deepseek-flash':
        raise ValueError('Actual user grant does not include this review recipient')
    return grant


def prepare(batch):
    directory, out = configure(batch)
    check_review_consent(batch)
    manifest = campaign.check()
    report = campaign.read(directory / 'report.json')
    cases = [c for c in manifest['cases'] if c['batch'] == batch]
    results = report['results']
    if (report['not_executed'] or len(results) != len(cases)
            or {r['task_id'] for r in results} != {c['task_id'] for c in cases}
            or any(r['stop_reasons'] for r in results)):
        raise ValueError('Batch incomplete or requires incident resolution; no automatic continuation')
    write_once(directory / 'OPERATION_CLOSED.json', {
        'batch': batch, 'teacher_execution_closed': True, 'automatic_retry': False,
        'report_sha256': campaign.sha(directory / 'report.json'), 'time': time.time()})
    files = dict(manifest['files'])
    for path in [GRANT, Path(__file__).resolve(), Path(source.__file__).resolve()]:
        files[str(path)] = campaign.sha(path)
    write_once(directory / 'manifest.json', {
        'operation_id': campaign.OP_ID, 'batch': batch, 'cases': cases, 'files': files,
        'campaign_manifest_sha256': campaign.sha(campaign.OUT / 'manifest.json')})
    source.prepare()
    plan = campaign.read(reviewer.SOURCE)
    if not plan['cases']:
        return {'batch': batch, 'review_calls': 0, 'rows': 0, 'held': plan['held_episodes']}
    result = reviewer.prepare(out)
    consent = check_review_consent(batch)
    grant = campaign.read(out / 'approval_template_NOT_AUTHORIZED.json')
    grant.update(approved=True, expires_unix=consent['expires_unix'],
                 user_instruction_reference=consent['user_reply_reference'] + ': ' + consent['explicit_user_reply'],
                 parent_grant_sha256=campaign.sha(GRANT))
    write_once(out / 'explicit_review_grant.json', grant)
    return result


def execute_review(batch):
    _, out = configure(batch)
    check_review_consent(batch)
    if not campaign.read(reviewer.SOURCE)['cases']:
        return {'cases_completed': 0, 'stop': None}
    if (out / 'execution_started.json').exists():
        raise ValueError('Review already attempted; no automatic replay')
    return reviewer.execute(out, out / 'explicit_review_grant.json')


def episode_decisions(source_plan, review_results):
    """Reject incomplete coverage and hold an entire disputed episode."""
    verdicts = {}
    for result in review_results:
        if (result.get('error') or not result['transport_and_format_passed']
                or not result['calibration_passed'] or result.get('settlement_halt')):
            raise ValueError('Review transport, calibration or accounting not complete')
        judgment = result['judgment']
        if judgment is None:
            raise ValueError('Missing actual judgment')
        for row in judgment['rows']:
            if row['row'] < 0:
                continue
            if row['row'] in verdicts:
                raise ValueError('Duplicate review row')
            verdicts[row['row']] = row
    if set(verdicts) != set(range(source_plan['rows'])):
        raise ValueError('Actual review does not cover the exact candidate rows')
    decisions = []
    for episode in source_plan['episodes']:
        disputed = [verdicts[i] for i in episode['rows_0based'] if verdicts[i]['verdict'] != 'acceptable']
        decisions.append({**episode, 'eligible_for_final_archive': not disputed,
                          'disputed_rows_retained': disputed,
                          'admission_rule': 'all source-audited decisions independently acceptable; otherwise hold whole episode'})
    return decisions


def audit_review_receipts(out, report):
    """Cross-check raw responses, exact bodies and actual settled ledger rows."""
    plan = campaign.read(out / 'plan.json')
    cfg = campaign.read(out / 'review_control.json')
    requests = [json.loads(line) for line in (out / 'review.api.jsonl').read_text().splitlines()]
    if len(requests) != len(plan['cases']) or len({r['reservation_id'] for r in requests}) != len(requests):
        raise ValueError('Review requests incomplete or repeated')
    audited = []
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger = {r['reservation_id']: dict(r) for r in db.execute(
            'SELECT o.*,r.actual,r.status FROM operation_accounting o JOIN reservations r ON r.id=o.reservation_id WHERE o.operation_id=?', (reviewer.ID,))}
        assert len(ledger) == len(requests)
        assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0] == 0
        for case, result, request in zip(plan['cases'], report['results'], requests):
            assert case['case_id'] == result['case_id'] == request['case_id']
            assert value_sha(case['body']) == case['body_sha256'] == request['body_sha256']
            assert campaign.read(out / (case['case_id'] + '.json')) == result
            rid = result['reservation_id']
            assert rid == request['reservation_id']
            path = out / (rid + '_response.json')
            response = campaign.read(path)
            raw = base64.b64decode(response['raw_response_b64'], validate=True)
            assert hashlib.sha256(raw).hexdigest() == response['raw_response_sha256']
            assert json.loads(raw) == response['data'] and response['body_sha256'] == case['body_sha256']
            data = response['data']
            receipt = ledger[rid]
            assert response['http_status'] == 200 and data['model'] == receipt['model'] == 'deepseek-flash'
            assert data['choices'][0]['finish_reason'] == 'stop'
            assert data['usage'] == result['usage'] == json.loads(receipt['usage_json'])
            assert receipt['status'] == 'http_200' and receipt['actual'] == data['usage']['total_tokens']
            assert validate(data['choices'][0]['message'], case['rows']) == result['judgment']
            audited.append({'reservation_id': rid, 'actual_tokens': receipt['actual'],
                            'response_sha256': campaign.sha(path), 'case_id': case['case_id']})
    return audited


def close(batch):
    directory, out = configure(batch)
    campaign.check()
    plan = campaign.read(reviewer.SOURCE)
    for path, digest in plan['source_files'].items():
        if campaign.sha(path) != digest:
            raise ValueError('Audited source changed: ' + path)
    if plan['cases']:
        review_manifest = campaign.read(out / 'manifest.json')
        for path, digest in review_manifest['files'].items():
            assert campaign.sha(path) == digest, path
        report = campaign.read(out / 'report.json')
        if report['stop'] or len(report['results']) != len(plan['cases']):
            raise ValueError('Review stopped or incomplete; resolve before next batch')
        decisions = episode_decisions(plan, report['results'])
        receipts = audit_review_receipts(out, report)
    else:
        decisions = episode_decisions(plan, [])
        receipts = []
    rows = [json.loads(line) for line in (source.OUT / 'train_candidate_not_admitted.jsonl').read_text().splitlines()]
    allowed = {i for d in decisions if d['eligible_for_final_archive'] for i in d['rows_0based']}
    with (directory / 'eligible_new_rows.jsonl').open('x') as stream:
        for i, row in enumerate(rows):
            if i in allowed:
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    write_once(directory / 'episode_review_dispositions.json', {
        'batch': batch, 'episodes': decisions, 'teacher_failures_held': plan['held_episodes'],
        'source_adjudication_overrides': [], 'formal_sft_accepted': False})
    added = []
    for prior in range(1, batch + 1):
        previous = campaign.OUT / ('batch_%02d' % prior)
        added.extend(json.loads(line) for line in (previous / 'eligible_new_rows.jsonl').read_text().splitlines())
    baseline = campaign.read(campaign.OUT / 'coverage_start.json')['baseline']['train.jsonl']
    families = {}
    for group, initial in baseline.items():
        selected = [r for r in added if r['group'] == group]
        families[group] = {'baseline_archive_rows': initial['rows'], 'baseline_episodes': initial['episodes'],
                           'new_eligible_rows': len(selected), 'new_eligible_episodes': len({r['episode_id'] for r in selected})}
    teacher_report = campaign.read(directory / 'report.json')
    actual_usage = {r['task_id']: r['summary']['budget'] for r in teacher_report['results']}
    result = {'batch': batch, 'source_review_complete': True, 'coverage_updated': families,
              'eligible_new_episodes': sum(d['eligible_for_final_archive'] for d in decisions),
              'eligible_new_rows': len(allowed), 'episode_dispositions': decisions,
              'review_receipt_crosschecks': receipts,
              'review_actual_tokens': sum(r['actual_tokens'] for r in receipts),
              'whole_episode_holds': plan['held_episodes'], 'teacher_actual_usage': actual_usage,
              'next_batch_decision': 'continue fixed remaining unexecuted eligible conditions' if batch < 7 else 'finite campaign complete; freeze after source accounting reconciliation',
              'remaining_explicit_gaps': campaign.read(campaign.OUT / 'coverage_start.json')['first_priority_gaps'],
              'eligible_rows_sha256': campaign.sha(directory / 'eligible_new_rows.jsonl'),
              'review_source_plan_sha256': campaign.sha(reviewer.SOURCE),
              'archive_not_yet_modified': True, 'formal_sft_accepted': False}
    write_once(directory / 'review_and_coverage_closed.json', result)
    return {k: result[k] for k in ['batch', 'eligible_new_episodes', 'eligible_new_rows', 'next_batch_decision']}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['prepare', 'review', 'close'])
    p.add_argument('--batch', type=int, required=True)
    args = p.parse_args()
    result = {'prepare': prepare, 'review': execute_review, 'close': close}[args.mode](args.batch)
    print(json.dumps(result, ensure_ascii=False), flush=True)
