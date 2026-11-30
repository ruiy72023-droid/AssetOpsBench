"""Recover the settled response for dev package 106 and continue from package 107."""
from __future__ import annotations

import argparse
import base64
from contextlib import suppress
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time

import continue_sft_dev_review_20261130 as previous
import run_system_reviews_20261120 as legacy
from industrial_agent import spending

review = previous.review
history = previous.history
PREDECESSOR = 'system_review_0c21047561784bf2'
RECOVERED = 'page_086_part_17'
RESERVATION = '114dad6a75a34b02bd65430f03bb2bc1'
REUSED = 106
NOTE = 'page_086_part_17_reconciliation_20261130.json'
STORAGE_RETRY_DELAYS = (0, 1, 2, 4, 8, 16, 30, 30, 30, 30, 30)
TRANSIENT_STORAGE_ERRORS = {errno.EIO, errno.ESTALE, errno.ETIMEDOUT, errno.EAGAIN, errno.EBUSY}


def retry_storage(operation, description):
    for delay in STORAGE_RETRY_DELAYS:
        time.sleep(delay)
        try:
            return operation()
        except OSError as error:
            if error.errno not in TRANSIENT_STORAGE_ERRORS:
                raise
            last_error = error
            print(f'Storage retry for {description}: {error}', flush=True)
    raise OSError(f'Storage unavailable for {description}') from last_error


class ReceiptWriter:
    """Keep the bytes locally until an exclusive, verified publish succeeds."""

    def __init__(self):
        self.spool = Path(tempfile.mkdtemp(prefix='assetops-stage6-receipts-'))

    def publish(self, path, raw, prior=None):
        path = Path(path)
        spool_key = hashlib.sha256(os.fsencode(path)).hexdigest()
        staged = self.spool / spool_key
        with staged.open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        retry_storage(lambda: self._publish(path, staged.read_bytes(), prior), f'{path} (local copy {staged})')
        staged.unlink()

    @staticmethod
    def _publish(path, raw, prior):
        try:
            existing = path.read_bytes()
        except FileNotFoundError:
            existing = None
        if existing == raw:
            return
        if existing != prior:
            raise FileExistsError(f'Existing file differs from expected content: {path}')
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.stage6-receipt-', delete=False) as stream:
                temp = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if temp.read_bytes() != raw:
                raise OSError(errno.EIO, f'Temporary file readback mismatch: {temp}')
            if prior is None:
                try:
                    os.link(temp, path)
                except FileExistsError:
                    if path.read_bytes() != raw:
                        raise
            else:
                os.replace(temp, path)
            if path.read_bytes() != raw:
                raise OSError(errno.EIO, f'Published file readback mismatch: {path}')
        finally:
            if temp is not None:
                with suppress(OSError):
                    temp.unlink(missing_ok=True)

    def append_call(self, path, record, prior):
        raw = (prior or b'') + (json.dumps(record) + '\n').encode()
        self.publish(path, raw, prior)
        return raw

    def write(self, path, value):
        self.publish(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())

    def persist(self, directory, record):
        path = Path(directory) / (record['reservation_id'] + '_' + record['event'] + '.json')
        self.publish(path, json.dumps(record, ensure_ascii=False, sort_keys=True).encode())


def persist_verified(writer, directory, record):
    path = directory / (record['reservation_id'] + '_' + record['event'] + '.json')
    if not path.exists():
        writer.persist(directory, {**record, 'time': time.time()})
    observed = review.read(path)
    observed_time = observed.pop('time')
    if observed != record or not isinstance(observed_time, (int, float)):
        raise ValueError(f'Receipt disagrees with provider evidence: {path}')
    return path


def reconcile(directory, writer):
    manifest, plan = review.check(directory)
    report = review.read(directory / 'report.json')
    journal = previous.journal(directory)
    cfg = review.read(directory / 'authorized_control.json')
    index = REUSED - previous.PREFIX - 1
    case = plan['cases'][index]
    if (manifest['operation_id'] != PREDECESSOR or plan['operation_id'] != PREDECESSOR
            or report['operation_id'] != PREDECESSOR or cfg['batch_id'] != PREDECESSOR
            or len(report['results']) != index or len(journal) != index + 1
            or case['case_id'] != RECOVERED or journal[-1] != previous.call_record(case, RESERVATION)
            or review.value_sha(case['body']) != case['body_sha256']
            or not (directory / 'OPERATION_CLOSED.json').exists()
            or RESERVATION + '_settled.json' not in report['stop']['message']):
        raise ValueError('Interrupted result is outside the original reviewed request range')
    receipt_dir = Path(cfg['receipt_directory'])
    raw_path = directory / (RESERVATION + '_response.json')
    receipt = review.read(raw_path)
    raw = base64.b64decode(receipt['raw_response_b64'], validate=True)
    data = json.loads(raw)
    usage = review.read_usage(data)
    choice, = data['choices']
    reserved_path = receipt_dir / (RESERVATION + '_reserved.json')
    reserved = review.read(reserved_path)
    amount = case['input_bytes'] + case['body']['max_tokens']
    if (receipt['http_status'] != 200 or receipt['case_id'] != RECOVERED
            or receipt['body_sha256'] != case['body_sha256'] or hashlib.sha256(raw).hexdigest() != receipt['raw_response_sha256']
            or data['model'] != manifest['model'] or not usage or choice['finish_reason'] != 'stop'
            or usage['completion_tokens'] > case['body']['max_tokens'] or usage['total_tokens'] > amount
            or reserved['reservation_id'] != RESERVATION or reserved['operation_id'] != PREDECESSOR
            or reserved['reserved_tokens'] != amount or reserved['account_point_reservations']
            or reserved['cash_reservation'] is not None or case['expected_calibration']):
        raise ValueError('Original response or reservation cannot support settlement')
    judgment = review.validate(choice['message'], case['rows'])
    actual = usage['total_tokens']
    settled = {'event': 'settled', 'reservation_id': RESERVATION, 'batch': PREDECESSOR,
               'reported_tokens': actual, 'unknown_usage_keeps_reservation': False, 'http_status': 200,
               'halt_reason': None, 'account_point_usage': [], 'cash_usage': None}
    operation_usage = {'event': 'operation_usage', 'reservation_id': RESERVATION,
                       'operation_id': PREDECESSOR, 'usage': usage, 'http_status': 200,
                       'platform_billed_cny_verified': False, 'fee_guard': 'disabled'}
    settled_path = receipt_dir / (RESERVATION + '_settled.json')
    placeholder = directory / (RESERVATION + '_original_empty_settled.json')
    with (directory / 'review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(cfg['ledger_path'], timeout=30) as db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?',
                             (RESERVATION,)).fetchone()
            op = db.execute('SELECT operation_id,model,usage_json FROM operation_accounting WHERE reservation_id=?',
                            (RESERVATION,)).fetchone()
            attempt = db.execute('SELECT plan,case_id FROM contract_probe_attempts WHERE reservation_id=?',
                                 (RESERVATION,)).fetchone()
            kind = row[-1] if row else None
            if (kind not in ('settling', 'http_200') or row[:3] != (PREDECESSOR, amount, actual)
                    or not op or op[:2] != (PREDECESSOR, manifest['model'])
                    or (op[2] is not None and json.loads(op[2]) != usage)
                    or attempt != (review.value_sha(plan), RECOVERED)
                    or db.execute('SELECT 1 FROM halted_batches WHERE batch=?', (PREDECESSOR,)).fetchone()
                    or db.execute('SELECT 1 FROM cash_reservations WHERE reservation_id=?', (RESERVATION,)).fetchone()):
                raise ValueError('Ledger reservation or previous settlement differs from the source')
            if settled_path.exists() and settled_path.read_bytes() == b'':
                if kind != 'settling':
                    raise ValueError('Already settled request has an empty receipt')
                stat = settled_path.stat()
                writer.write(placeholder, {'original_path': str(settled_path), 'size_bytes': stat.st_size,
                                          'mode': oct(stat.st_mode & 0o777), 'mtime_ns': stat.st_mtime_ns,
                                          'sha256': review.sha(settled_path)})
                settled_path.unlink()
            until = persist_verified(writer, receipt_dir, settled)
            usage_path = persist_verified(writer, receipt_dir, operation_usage)
            for path in (until, usage_path):
                digest = review.sha(path)
                recorded = db.execute('SELECT sha256 FROM receipt_hashes WHERE filename=?', (path.name,)).fetchone()
                if recorded not in (None, (digest,)):
                    raise ValueError(f'Existing receipt digest changed: {path}')
                db.execute('INSERT OR IGNORE INTO receipt_hashes VALUES (?,?)', (path.name, digest))
            db.execute("UPDATE reservations SET status='http_200' WHERE id=? AND status='settling'", (RESERVATION,))
            db.execute('UPDATE operation_accounting SET usage_json=? WHERE reservation_id=?',
                       (json.dumps(usage, ensure_ascii=False), RESERVATION))
        with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
            verified = db.execute(
                'SELECT r.status,r.actual,o.usage_json FROM reservations r '
                'JOIN operation_accounting o ON r.id=o.reservation_id WHERE r.id=?', (RESERVATION,)).fetchone()
            if verified[:2] != ('http_200', actual) or json.loads(verified[2]) != usage:
                raise ValueError('Ledger settlement readback does not match source response')
    sources = [raw_path, settled_path, reserved_path, usage_path]
    if placeholder.exists():
        sources.append(placeholder)
    note = {'operation_id': PREDECESSOR, 'case_id': RECOVERED, 'reservation_id': RESERVATION,
            'body_sha256': case['body_sha256'], 'reservation_status': 'http_200', 'judgment': judgment,
            'usage': usage, 'source_sha256': {str(path): review.sha(path) for path in sources}}
    writer.write(directory / NOTE, note)
    return note


def case_index(case):
    return {k: case[k] for k in ('case_id', 'rows', 'body_sha256')}


def prepare(directory, source, output, writer):
    if source.parent != directory.parent or output.parent != directory.parent:
        raise ValueError('Restart artifacts must stay inside the same completed dev operation')
    manifest, plan, latest, failures, receipts = history.verified_cases(directory)
    note = review.read(directory / NOTE)
    report = review.read(directory / 'report.json')
    expected = [previous.call_record(case, result['reservation_id']) for case, result in
                zip(plan['cases'][:len(latest)], report['results'], strict=True)]
    expected.append(previous.call_record(plan['cases'][len(latest)], RESERVATION))
    if (manifest['operation_id'] != PREDECESSOR or len(latest) != REUSED - previous.PREFIX - 1 or failures
            or note['case_id'] != RECOVERED or note['reservation_status'] != 'http_200'
            or previous.journal(directory) != expected or len({r['reservation_id'] for r in expected}) != len(expected)):
        raise ValueError('Previous batch does not cover the verified ordered continuation')
    cfg = review.read(directory / 'authorized_control.json')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        count, = db.execute('SELECT count(*) FROM operation_accounting WHERE operation_id=?', (PREDECESSOR,)).fetchone()
        inflight, = db.execute("SELECT count(*) FROM reservations WHERE status in ('reserved','settling')").fetchone()
    if count != len(expected) or inflight:
        raise ValueError('Ledger contains an unverified or unclosed attempt')
    old = review.read(Path(plan['source_plan']).parent / 'verified_prefix.json')
    if len(old['reused_results']) != previous.PREFIX or old['remaining_cases'] != [case_index(c) for c in plan['cases']]:
        raise ValueError('Frozen request range differs from the first continuation proof')
    reused = [{**v, 'review_operation_id': old['operation_id']} for v in old['reused_results']]
    reused.extend({**v, 'review_operation_id': PREDECESSOR} for v in latest.values())
    reused.extend({**v, 'review_operation_id': PREDECESSOR} for v in note['judgment']['rows'])
    cases = plan['cases'][len(expected):]
    rows = [item['row'] for item in reused] + [c['rows'][0] for c in cases]
    order = [c['case_id'] for c in plan['cases']]
    if (len(reused) != REUSED or rows != [-1, -2, -3, *range(previous.TOTAL - 3)]
            or order != old['original_order'][previous.PREFIX:]):
        raise ValueError('Restart must account for all original review packages exactly once')
    retry_storage(source.mkdir, str(source))
    coverage = source / 'verified_history.json'
    writer.write(coverage, {'reused_results': reused, 'original_order': old['original_order'],
                            'remaining_cases': [case_index(c) for c in cases]})
    files = {**manifest['source_sha256'], **receipts, **note['source_sha256']}
    evidence = Path(plan['source_plan']).parent / 'trajectory_evidence_index.json'
    for path in (Path(__file__).resolve(), coverage, evidence, *(directory / name for name in (
            NOTE, 'manifest.json', 'report.json', 'review.api.jsonl', 'OPERATION_CLOSED.json',
            'execution_started.json', 'current_review_grant.json', 'authorized_control.json',
            'authorized_control_identity.json'))):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    writer.write(pending, {'cases': cases, 'episodes': plan['episodes'],
                          'operation_manifest_sha256': plan['operation_manifest_sha256'],
                          'source_files': files, 'model': manifest['model'], 'endpoint': manifest['endpoint'],
                          'egress_authorized': False, 'requests_sent': 0})
    review.write = writer.write
    scope = review.freeze(pending, output)
    scope.update(first_package=REUSED + 1, first_case=cases[0]['case_id'], last_case=cases[-1]['case_id'],
                 reused=REUSED, total=previous.TOTAL, endpoint=manifest['endpoint'],
                 review_manifest_sha256=review.sha(output / 'manifest.json'))
    writer.write(source / 'scope.json', scope)
    return scope


def finalize(output, writer, adjudication=None):
    manifest, plan, latest, failures, _ = history.verified_cases(output, complete=True)
    previous.verify_journal(output, manifest, plan, len(plan['cases']), len(plan['cases']))
    source = Path(plan['source_plan']).parent
    proof = review.read(source / 'verified_history.json')
    reused = {v['row']: v for v in proof['reused_results']}
    if (failures or len(reused) != REUSED or set(reused) & set(latest)
            or set(reused) | set(latest) != set(range(-3, previous.TOTAL - 3))
            or proof['remaining_cases'] != [case_index(c) for c in plan['cases']]):
        raise ValueError('Combined review lacks exact 253-package coverage')
    verdicts = {**reused, **{row: {**item, 'review_operation_id': manifest['operation_id']}
                            for row, item in latest.items()}}
    origin = output.parent / 'independent_temporal_resume_source_20261130'
    evidence = review.read(origin / 'trajectory_evidence_index.json')
    if evidence['operation_manifest_sha256'] != plan['operation_manifest_sha256']:
        raise ValueError('Evidence index refers to another actor')
    decisions = review.read(adjudication) if adjudication is not None else {}
    scores, baseline = previous.baseline_evaluation()
    episodes, flagged = [], {}
    for episode in plan['episodes']:
        task = episode['task_id']
        rows = episode['rows_0based']
        task_evidence = evidence['tasks'][task]
        if (task_evidence['packages'] != [proof['original_order'][row + 3] for row in rows]
                or any(review.sha(path) != digest for path, digest in task_evidence['source_sha256'].items())):
            raise ValueError(f'Source trail changed for {task}')
        entries = [verdicts[row] for row in rows]
        bad = {v['row'] for v in entries if v['verdict'] != 'acceptable'}
        if bad:
            flagged[task] = {'flagged': [{'package_id': proof['original_order'][row + 3], **verdicts[row]}
                                        for row in sorted(bad)], 'whole_chain': entries[-1],
                             'trajectory_evidence': task_evidence}
        selected = decisions.get(task, [])
        if adjudication is not None and ({v['row'] for v in selected} != bad or len(selected) != len(bad)
                or any(type(v['accepted']) is not bool or not v['reason'] or not v['evidence_refs'] for v in selected)):
            raise ValueError(f'Flagged pages need original evidence and a decision for {task}')
        episodes.append({**episode, 'whole_episode_reviewed': True, 'verdicts': entries,
                         'source_adjudications': selected, 'accepted': all(v['accepted'] for v in selected),
                         'baseline': scores[task]})
    if flagged and adjudication is None:
        queue = output / 'trajectory_adjudication_queue.json'
        writer.write(queue, {'verified_packages': previous.TOTAL, 'flagged_trajectories': flagged,
                             'baseline_adjudication_guidance': previous.paired.GUIDANCE})
        return {'verified_packages': previous.TOTAL, 'status': 'trajectory_adjudication_pending',
                'trajectory_adjudication_queue': str(queue)}
    if set(decisions) != set(flagged):
        raise ValueError('Adjudication must cover exactly the flagged trajectories')
    semantic = output / 'semantic_review.json'
    writer.write(semantic, {'operation_manifest_sha256': plan['operation_manifest_sha256'],
                            'review_operation_id': manifest['operation_id'], 'reviewer_independent': True,
                            'reviewer_model': manifest['model'], 'baseline': baseline, 'episodes': episodes})
    passed = sum(ep['accepted'] for ep in episodes)
    evaluation = {'fixed_denominator': 9, 'verified_review_packages': previous.TOTAL,
                  'reused_packages': REUSED, 'new_packages': len(latest),
                  'program_success_count': 9, 'confirmed_primary_success_count': passed,
                  'baseline_program_success_count': 5, 'baseline_semantic_success_count': 5,
                  'program_difference': 4, 'semantic_difference': passed - 5,
                  'semantic_review_sha256': review.sha(semantic),
                  'episodes': [{'task_id': ep['task_id'], 'baseline': ep['baseline'],
                                'sft_program_passed': True, 'sft_semantic_passed': ep['accepted']}
                               for ep in episodes]}
    writer.write(output / 'evaluation.json', evaluation)
    return evaluation


def protect_storage_reads():
    read, digest = review.read, review.sha
    scope_check = review.accounting.request_scope_check

    def checked_scope(*args, **kwargs):
        return retry_storage(lambda: scope_check(*args, **kwargs), 'request authorization')

    legacy.read = review.read = lambda path: retry_storage(lambda: read(path), path)
    legacy.sha = review.sha = lambda path: retry_storage(lambda: digest(path), path)
    review.accounting.request_scope_check = checked_scope


def send_one(output, cfg, plan_digest, case, key, writer, journal):
    import httpx

    request = case['body']
    cap = request['max_tokens']
    if review.endpoint_for_model('deepseek-flash') != review.ENDPOINT:
        raise ValueError('Independent review endpoint changed')
    reservation = review.accounting.reserve(
        cfg, 'deepseek-flash', case['input_bytes'], cap, request['messages'], request,
        purpose='source_bound_semantic_review_20261114', request_scope=str(output / 'review.api.jsonl'),
        probe={'plan_sha256': plan_digest, 'case_id': case['case_id']})
    rid = reservation['id']
    # The call is journaled durably before making a single network request.
    journal = writer.append_call(output / 'review.api.jsonl', previous.call_record(case, rid), journal)
    status = usage = judgment = failure = financial_error = None
    try:
        with httpx.Client(timeout=300, trust_env=False, transport=httpx.HTTPTransport(retries=0),
                          follow_redirects=False) as client:
            response = review.post(client, review.ENDPOINT, key, request, 300)
        status, raw = response.status_code, response.content
        writer.write(output / (rid + '_response.json'), {
            'case_id': case['case_id'], 'http_status': status, 'raw_response_b64': base64.b64encode(raw).decode(),
            'raw_response_sha256': hashlib.sha256(raw).hexdigest(), 'body_sha256': case['body_sha256']})
        data = response.json()
        usage = review.read_usage(data) if status == 200 else None
        if status != 200 or usage is None or data.get('model') != 'deepseek-flash' or usage['completion_tokens'] > cap:
            financial_error = 'http_identity_usage_or_cap'
            raise ValueError(financial_error)
        choice = data['choices'][0]
        if choice['finish_reason'] != 'stop':
            raise ValueError('Incomplete review: ' + str(choice['finish_reason']))
        judgment = review.validate(choice['message'], case['rows'])
    except Exception as error:
        failure = {'kind': type(error).__name__, 'message': str(error)}
        if usage is None:
            financial_error = financial_error or 'unknown_usage'
    settled = review.accounting.settle(reservation, usage, status, failure_reason=financial_error)
    calibrated = not case['expected_calibration'] or (
        judgment is not None and judgment['rows'][0]['verdict'] == case['expected_calibration'])
    result = {'case_id': case['case_id'], 'rows': case['rows'], 'judgment': judgment, 'reservation_id': rid,
              'transport_and_format_passed': failure is None, 'calibration_passed': calibrated,
              'error': failure, 'usage': usage, 'settlement_halt': settled.get('halt_reason'), 'data_accepted': False}
    return result, journal


def execute(output, reply, writer):
    manifest, plan = review.check(output)
    scope = review.read(Path(plan['source_plan']).parent / 'scope.json')
    cases = plan['cases']
    if (scope['review_manifest_sha256'] != review.sha(output / 'manifest.json')
            or manifest['calls'] != len(cases) or len(cases) != previous.TOTAL - REUSED
            or cases[0]['case_id'] != 'page_086_part_18'):
        raise ValueError('Restart operation is not the exact unsent request suffix')
    if manifest['endpoint'] != review.ENDPOINT or manifest['max_output_tokens_each'] != review.OUTPUT_LIMIT:
        raise ValueError('Review endpoint or output cap changed')
    key = retry_storage(lambda: review.credential(manifest['model']), 'review credential read')
    legacy.write = review.write = writer.write
    spending.persist = review.accounting.persist = writer.persist
    results, stop, journal = [], None, None
    lock_path = output / 'review.lock'
    with retry_storage(lambda: lock_path.open('a'), lock_path) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any((output / name).exists() for name in ('execution_started.json', 'review.api.jsonl',
                                                     'OPERATION_CLOSED.json', 'STOP_REQUESTED.json')):
            raise ValueError('A started or closed batch cannot be reopened')
        review.authorize(output, reply)
        grant_path = output / 'current_review_grant.json'
        cfg_path = output / 'authorized_control.json'
        grant, cfg = review.read(grant_path), review.read(cfg_path)
        if (grant['user_authorized'] is not True or grant['calls'] != len(cases)
                or grant['manifest_sha256'] != scope['review_manifest_sha256']
                or grant['endpoint'] != review.ENDPOINT or cfg['max_output_tokens'] != review.OUTPUT_LIMIT
                or review.sha(cfg_path) != review.read(output / 'authorized_control_identity.json')['sha256']):
            raise PermissionError('Grant or control does not bind the exact request range')
        writer.write(output / 'execution_started.json', {'at': time.time(), 'grant_sha256': review.sha(grant_path)})
        plan_digest = review.value_sha(plan)
        try:
            for case in cases:
                if retry_storage((output / 'STOP_REQUESTED.json').exists, 'user stop marker'):
                    raise RuntimeError('User stopped review')
                if case['body']['max_tokens'] != review.OUTPUT_LIMIT or review.value_sha(case['body']) != case['body_sha256']:
                    raise ValueError('Frozen body has changed')
                result, journal = send_one(output, cfg, plan_digest, case, key, writer, journal)
                writer.write(output / (case['case_id'] + '.json'), result)
                results.append(result)
                print(json.dumps({'case': case['case_id'], 'transport_and_format_passed': result['transport_and_format_passed'],
                                  'calibration_passed': result['calibration_passed']}), flush=True)
                if not result['transport_and_format_passed'] or not result['calibration_passed'] or result['settlement_halt']:
                    stop = case['case_id']
                    break
        except Exception as error:
            stop = {'kind': type(error).__name__, 'message': str(error)}
            raise
        finally:
            writer.write(output / 'report.json', {'operation_id': manifest['operation_id'], 'results': results,
                         'stop': stop, 'accepted_for_training': False, 'automatic_retry': False})
            writer.write(output / 'OPERATION_CLOSED.json', {'at': time.time(), 'automatic_continuation': False})
    result = {'completed': len(results), 'expected': len(cases), 'stop': stop}
    if stop is None and len(results) == len(cases):
        result['review'] = finalize(output, writer)
    writer.write(output / 'review_workflow.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    reconcile_command = commands.add_parser('reconcile')
    reconcile_command.add_argument('directory', type=Path)
    prepare_command = commands.add_parser('prepare')
    for name in ('directory', 'source', 'output'):
        prepare_command.add_argument(name, type=Path)
    execute_command = commands.add_parser('execute')
    execute_command.add_argument('output', type=Path)
    execute_command.add_argument('--reply-file', required=True, type=Path)
    finalize_command = commands.add_parser('finalize')
    finalize_command.add_argument('output', type=Path)
    finalize_command.add_argument('--adjudication', type=Path)
    args = parser.parse_args()
    writer = ReceiptWriter()
    protect_storage_reads()
    if args.command == 'reconcile':
        result = reconcile(args.directory.resolve(), writer)
    elif args.command == 'prepare':
        result = prepare(args.directory.resolve(), args.source.resolve(), args.output.resolve(), writer)
    elif args.command == 'execute':
        result = execute(args.output.resolve(), args.reply_file.read_text(), writer)
    else:
        result = finalize(args.output.resolve(), writer, args.adjudication)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    writer.spool.rmdir()


if __name__ == '__main__':
    main()
