"""Repair a complete single-row judgment and finish the frozen SFT dev review."""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import restart_sft_dev_review_20261130 as restart

review = restart.review
legacy = restart.legacy
previous = restart.previous
STRICT_VALIDATE = review.validate
OLDER_BATCH = 'system_review_b92d8a8ed123418f'
REPAIR_CASE = 'page_223_part_07'
REPAIR_RESERVATION = 'ff5344a7ba0b4f4ebcdb7b312e4d2ef5'
FIRST_CASE = 'page_223_part_08'
REUSED = 233
ATTEMPTED = 127


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate JSON key in review')
    return result


def restore_wrapper(message, expected):
    row = json.loads(message['content'], object_pairs_hook=unique_object)
    if (not isinstance(row, dict) or set(row) != {'row', 'verdict', 'reason', 'evidence_refs'}
            or type(row['row']) is not int or [row['row']] != expected):
        raise ValueError('Response is not an exact single requested verdict row')
    if message.get('tool_calls'):
        raise ValueError('Review response requested tools')
    return STRICT_VALIDATE({**message, 'content': json.dumps({'rows': [row]}, ensure_ascii=False)}, expected)


def verified_response(directory, manifest, case, result, ledger):
    rid = result['reservation_id']
    path = directory / (rid + '_response.json')
    receipt = review.read(path)
    raw = base64.b64decode(receipt['raw_response_b64'], validate=True)
    response = json.loads(raw)
    usage = review.read_usage(response)
    choice, = response['choices']
    entry = ledger.execute(
        'SELECT r.status,r.actual,r.batch,o.operation_id,o.model,o.usage_json '
        'FROM reservations r JOIN operation_accounting o ON r.id=o.reservation_id WHERE r.id=?',
        (rid,)).fetchone()
    if (result['case_id'] != case['case_id'] or result['rows'] != case['rows']
            or receipt['case_id'] != case['case_id'] or receipt['http_status'] != 200
            or receipt['body_sha256'] != case['body_sha256'] or review.value_sha(case['body']) != case['body_sha256']
            or hashlib.sha256(raw).hexdigest() != receipt['raw_response_sha256']
            or choice['finish_reason'] != 'stop' or response['model'] != manifest['model']
            or not usage or usage != result['usage'] or usage['completion_tokens'] > case['body']['max_tokens']
            or result['settlement_halt'] or not result['calibration_passed'] or not entry
            or entry[:5] != ('http_200', usage['total_tokens'], OLDER_BATCH, OLDER_BATCH, manifest['model'])
            or json.loads(entry[5]) != usage or review.read(directory / (case['case_id'] + '.json')) != result):
        raise ValueError(f'Review response or ledger entry differs for {case["case_id"]}')
    return path, choice['message'], usage


def prepare(directory, source, output, writer):
    if directory.parent != source.parent or directory.parent != output.parent:
        raise ValueError('Use new review folders in the same dev operation')
    manifest, plan = review.check(directory)
    report = review.read(directory / 'report.json')
    cfg = review.read(directory / 'authorized_control.json')
    grant_path = directory / 'current_review_grant.json'
    if (manifest['operation_id'] != OLDER_BATCH or plan['operation_id'] != OLDER_BATCH
            or report['operation_id'] != OLDER_BATCH or report['stop'] != REPAIR_CASE
            or len(report['results']) != ATTEMPTED or len(plan['cases']) != 147
            or review.read(directory / 'OPERATION_CLOSED.json')['automatic_continuation'] is not False
            or review.read(directory / 'execution_started.json')['grant_sha256'] != review.sha(grant_path)
            or cfg['operation_fee_waiver']['sha256'] != review.sha(grant_path)):
        raise ValueError('Historical review is not the expected closed batch')
    files = {**manifest['source_sha256'],
             **previous.verify_journal(directory, manifest, plan, ATTEMPTED, ATTEMPTED)}
    old = review.read(Path(plan['source_plan']).parent / 'verified_history.json')
    reused = old['reused_results']
    if (len(reused) != 106 or old['remaining_cases'] != [restart.case_index(c) for c in plan['cases']]
            or old['original_order'][106:] != [c['case_id'] for c in plan['cases']]):
        raise ValueError('Previously verified prefix differs from the original scope')

    recovery = None
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as ledger:
        if ledger.execute("SELECT id FROM reservations WHERE status IN ('reserved','settling')").fetchone():
            raise ValueError('Another reservation is still open')
        for case, result in zip(plan['cases'][:ATTEMPTED], report['results'], strict=True):
            path, message, usage = verified_response(directory, manifest, case, result, ledger)
            digest = review.sha(path)
            files[str(path)] = digest
            if case['case_id'] == REPAIR_CASE:
                if (result['reservation_id'] != REPAIR_RESERVATION or result['transport_and_format_passed']
                        or result['error'] != {'kind': 'ValueError', 'message': 'review schema'}
                        or result['judgment'] is not None or case['rows'] != [229]):
                    raise ValueError('Unexpected format failure or reservation for package 233')
                judgment = restore_wrapper(message, case['rows'])
                recovery = {'case_id': REPAIR_CASE, 'package_number': REUSED,
                            'reservation_id': REPAIR_RESERVATION, 'operation_id': OLDER_BATCH,
                            'original_response': str(path), 'original_response_sha256': digest,
                            'format_repair': 'wrap exact returned row as {"rows": [row]}',
                            'body_sha256': case['body_sha256'], 'usage': usage,
                            'ledger_status': 'http_200', 'judgment': judgment}
            else:
                judgment = STRICT_VALIDATE(message, case['rows'])
                if not result['transport_and_format_passed'] or judgment != result['judgment']:
                    raise ValueError(f'Previously accepted raw judgment changed for {case["case_id"]}')
            reused.extend({**row, 'review_operation_id': OLDER_BATCH} for row in judgment['rows'])

    remaining = plan['cases'][ATTEMPTED:]
    if (recovery is None or len(reused) != REUSED or len(remaining) != previous.TOTAL - REUSED
            or remaining[0]['case_id'] != FIRST_CASE or remaining[-1]['case_id'] != 'whole_chain_249'
            or [r['row'] for r in reused] + [c['rows'][0] for c in remaining]
            != [-1, -2, -3, *range(previous.TOTAL - 3)]):
        raise ValueError('Coverage must be exactly the 233 verified packages and 20 unsent bodies')
    restart.retry_storage(source.mkdir, str(source))
    repair_path = source / (REPAIR_CASE + '_format_recovery.json')
    writer.write(repair_path, recovery)
    proof = source / 'verified_history.json'
    writer.write(proof, {'reused_results': reused, 'original_order': old['original_order'],
                         'remaining_cases': [restart.case_index(c) for c in remaining]})
    for path in (Path(__file__).resolve(), repair_path, proof):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    writer.write(pending, {'cases': remaining, 'episodes': plan['episodes'],
                          'operation_manifest_sha256': plan['operation_manifest_sha256'],
                          'source_files': files, 'model': manifest['model'], 'endpoint': manifest['endpoint'],
                          'egress_authorized': False, 'requests_sent': 0})
    review.write = writer.write
    frozen = review.freeze(pending, output)
    frozen.update(first_package=REUSED + 1, first_case=FIRST_CASE, last_case=remaining[-1]['case_id'],
                  reused=REUSED, total=previous.TOTAL, endpoint=manifest['endpoint'],
                  review_manifest_sha256=review.sha(output / 'manifest.json'))
    writer.write(source / 'scope.json', frozen)
    return frozen


def validate(message, rows):
    try:
        return STRICT_VALIDATE(message, rows)
    except ValueError as error:
        if str(error) != 'review schema':
            raise
        return restore_wrapper(message, rows)


def finalize(output, writer, adjudication=None):
    # Use the same full-scope comparison against the original 8B baseline.
    restart.REUSED = REUSED
    return restart.finalize(output, writer, adjudication)


def execute(output, reply, writer):
    manifest, plan = review.check(output)
    scope = review.read(Path(plan['source_plan']).parent / 'scope.json')
    cases = plan['cases']
    if (manifest['operation_id'] != scope['operation_id']
            or scope['review_manifest_sha256'] != review.sha(output / 'manifest.json')
            or manifest['calls'] != len(cases) or len(cases) != previous.TOTAL - REUSED
            or cases[0]['case_id'] != FIRST_CASE or cases[-1]['case_id'] != 'whole_chain_249'
            or manifest['endpoint'] != review.ENDPOINT or manifest['model'] != 'deepseek-flash'
            or manifest['max_output_tokens_each'] != review.OUTPUT_LIMIT):
        raise ValueError('New request suffix must cover exactly packages 234–253')
    key = restart.retry_storage(lambda: review.credential(manifest['model']), 'review credential read')
    legacy.write = review.write = writer.write
    restart.spending.persist = review.accounting.persist = writer.persist
    results, stop, journal = [], None, None
    lock_path = output / 'review.lock'
    with restart.retry_storage(lambda: lock_path.open('a'), lock_path) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any((output / name).exists() for name in ('execution_started.json', 'review.api.jsonl',
                                                     'OPERATION_CLOSED.json', 'STOP_REQUESTED.json')):
            raise ValueError('An existing batch cannot be reopened')
        review.authorize(output, reply)
        cfg_path = output / 'authorized_control.json'
        grant_path = output / 'current_review_grant.json'
        grant, cfg = review.read(grant_path), review.read(cfg_path)
        grant_sha = review.sha(grant_path)
        if (grant['user_authorized'] is not True or grant['manifest_sha256'] != scope['review_manifest_sha256']
                or grant['calls'] != len(cases) or grant['endpoint'] != review.ENDPOINT
                or cfg['max_output_tokens'] != review.OUTPUT_LIMIT or cfg['operation_fee_waiver']['sha256'] != grant_sha
                or review.sha(cfg_path) != review.read(output / 'authorized_control_identity.json')['sha256']):
            raise PermissionError('Grant and accounting control must bind the exact request suffix')
        writer.write(output / 'execution_started.json', {'at': time.time(), 'grant_sha256': grant_sha})
        digest = review.value_sha(plan)
        try:
            for case in cases:
                if restart.retry_storage((output / 'STOP_REQUESTED.json').exists, 'user stop marker'):
                    raise RuntimeError('User stopped the review')
                if case['body']['max_tokens'] != review.OUTPUT_LIMIT or review.value_sha(case['body']) != case['body_sha256']:
                    raise ValueError('A frozen request body changed')
                result, journal = restart.send_one(output, cfg, digest, case, key, writer, journal)
                if result['judgment'] is not None:
                    response_file = output / (result['reservation_id'] + '_response.json')
                    receipt = review.read(response_file)
                    raw = json.loads(base64.b64decode(receipt['raw_response_b64'], validate=True))
                    content = json.loads(raw['choices'][0]['message']['content'], object_pairs_hook=unique_object)
                    if 'rows' not in content:
                        writer.write(output / (case['case_id'] + '_format_recovery.json'), {
                            'original_response_sha256': review.sha(response_file),
                            'format_repair': 'wrap exact returned row as {"rows": [row]}',
                            'judgment': result['judgment'], 'reservation_id': result['reservation_id']})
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
    outcome = {'completed': len(results), 'expected': len(cases), 'stop': stop}
    if stop is None and len(results) == len(cases):
        outcome['review'] = finalize(output, writer)
    writer.write(output / 'review_workflow.json', outcome)
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    offline = commands.add_parser('prepare')
    for name in ('previous', 'source', 'output'):
        offline.add_argument(name, type=Path)
    online = commands.add_parser('execute')
    online.add_argument('output', type=Path)
    online.add_argument('--reply-file', required=True, type=Path)
    summary = commands.add_parser('finalize')
    summary.add_argument('output', type=Path)
    summary.add_argument('--adjudication', type=Path)
    args = parser.parse_args()
    writer = restart.ReceiptWriter()
    restart.protect_storage_reads()
    if args.command == 'prepare':
        result = prepare(args.previous.resolve(), args.source.resolve(), args.output.resolve(), writer)
    else:
        legacy.validate = review.validate = validate
        if args.command == 'execute':
            result = execute(args.output.resolve(), args.reply_file.read_text(), writer)
        else:
            result = finalize(args.output.resolve(), writer, args.adjudication)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    writer.spool.rmdir()


if __name__ == '__main__':
    main()
