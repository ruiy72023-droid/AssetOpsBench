"""Continue the SFT dev review after the closed, unbilled connection failure."""
from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3

import finish_sft_dev_review_20261130 as finish

review = finish.review
restart = finish.restart
previous = restart.previous
PARENT = 'system_review_0870d1208aec49ff'
CASE = 'page_223_part_17'
RESERVATION = 'fa373f7b2b864b32a6f6dcf8de1ba00e'
REUSED = 242


def check_unknown(directory, cfg, case, result, ledger):
    if (result['case_id'] != CASE or result['rows'] != case['rows'] or case['rows'] != [239]
            or result['reservation_id'] != RESERVATION
            or result['error'] != {'kind': 'APIConnectionError', 'message': 'Connection error.'}
            or result['transport_and_format_passed'] or not result['calibration_passed']
            or result['usage'] is not None or result['judgment'] is not None
            or result['settlement_halt'] != 'unknown_usage'
            or review.read(directory / (CASE + '.json')) != result
            or (directory / (RESERVATION + '_response.json')).exists()):
        raise ValueError('Package 243 does not match the verified connection failure')

    amount = case['input_bytes'] + case['body']['max_tokens']
    row = ledger.execute(
        'SELECT r.batch,r.status,r.reserved,r.actual,o.operation_id,o.model,o.usage_json '
        'FROM reservations r JOIN operation_accounting o ON r.id=o.reservation_id WHERE r.id=?',
        (RESERVATION,)).fetchone()
    if row != (PARENT, 'unknown_response', amount, None, PARENT, 'deepseek-flash', 'null'):
        raise ValueError('Original connection failure ledger row changed')
    receipts = Path(cfg['receipt_directory'])
    reserved, settled, usage_receipt = [
        receipts / (RESERVATION + '_' + name + '.json')
        for name in ('reserved', 'settled', 'operation_usage')]
    begin, end, usage = (review.read(path) for path in (reserved, settled, usage_receipt))
    if (any(record['reservation_id'] != RESERVATION for record in (begin, end, usage))
            or begin['event'] != 'reserved' or begin['reserved_tokens'] != amount or begin['operation_id'] != PARENT
            or end['event'] != 'settled' or end['batch'] != PARENT or end['halt_reason'] != 'unknown_usage'
            or end['http_status'] is not None or end['reported_tokens'] is not None
            or end['unknown_usage_keeps_reservation'] is not True
            or usage['event'] != 'operation_usage' or usage['operation_id'] != PARENT
            or usage['http_status'] is not None or usage['usage'] is not None):
        raise ValueError('Durable accounting receipts do not match the historical reservation')
    return amount, {str(path): review.sha(path) for path in (reserved, settled, usage_receipt)}


def prepare(directory, source, output, platform_notes, writer):
    if source.parent != directory.parent or output.parent != directory.parent:
        raise ValueError('Continuation must be inside the same dev operation')
    manifest, plan = review.check(directory)
    cfg = review.read(directory / 'authorized_control.json')
    report = review.read(directory / 'report.json')
    attempts = report['results']
    if (manifest['operation_id'] != PARENT or plan['operation_id'] != PARENT
            or report['operation_id'] != PARENT or report['stop'] != CASE
            or len(attempts) != 10 or len(plan['cases']) != 20
            or review.read(directory / 'OPERATION_CLOSED.json')['automatic_continuation'] is not False):
        raise ValueError('Expected the exact closed 20-package predecessor')
    files = {**manifest['source_sha256'],
             **previous.verify_journal(directory, manifest, plan, len(attempts), len(attempts))}
    old = review.read(Path(plan['source_plan']).parent / 'verified_history.json')
    reused = old['reused_results']
    if (len(reused) != 233 or old['remaining_cases'] != [restart.case_index(c) for c in plan['cases']]
            or old['original_order'][233:] != [c['case_id'] for c in plan['cases']]):
        raise ValueError('Prior frozen work does not match original package history')

    failed_index = len(attempts) - 1
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as ledger:
        if ledger.execute("SELECT 1 FROM reservations WHERE status IN ('reserved','settling')").fetchone():
            raise ValueError('The ledger still has an open reservation')
        amount, accounting_evidence = check_unknown(directory, cfg, plan['cases'][failed_index], attempts[-1], ledger)
        finish.OLDER_BATCH = PARENT
        for case, result in zip(plan['cases'][:failed_index], attempts[:-1], strict=True):
            path, message, _ = finish.verified_response(directory, manifest, case, result, ledger)
            judgment = finish.validate(message, case['rows'])
            if not result['transport_and_format_passed'] or result['judgment'] != judgment:
                raise ValueError(f'Historical judgment changed for {case["case_id"]}')
            files[str(path)] = review.sha(path)
            reused.extend({**row, 'review_operation_id': PARENT} for row in judgment['rows'])

    tail = plan['cases'][failed_index:]
    if (len(reused) != REUSED or len(tail) != 11 or tail[0]['case_id'] != CASE
            or tail[-1]['case_id'] != 'whole_chain_249'
            or [v['row'] for v in reused] + [c['rows'][0] for c in tail]
            != [-1, -2, -3, *range(previous.TOTAL - 3)]):
        raise ValueError('Expected exactly 242 verified packages and the original final 11')
    restart.retry_storage(source.mkdir, str(source))
    note = source / (CASE + '_platform_accounting_confirmation.json')
    writer.write(note, {
        'package_number': 243, 'case_id': CASE, 'operation_id': PARENT, 'reservation_id': RESERVATION,
        'body_sha256': tail[0]['body_sha256'], 'platform_usage_source': 'user_reported_platform_data',
        'platform_confirmation_messages': platform_notes, 'platform_total_tokens': 0,
        'platform_charge': 0, 'independently_verified_platform_data': False,
        'original_ledger_status': 'unknown_response', 'original_response_available': False,
        'original_ledger_reported_tokens': None, 'historical_reserved_units': amount,
        'source_sha256': accounting_evidence})
    files.update(accounting_evidence)
    proof = source / 'verified_history.json'
    writer.write(proof, {'reused_results': reused, 'original_order': old['original_order'],
                         'remaining_cases': [restart.case_index(c) for c in tail]})
    for path in (Path(__file__).resolve(), note, proof, directory / (CASE + '.json')):
        files[str(path)] = review.sha(path)
    pending = source / 'review_plan_NOT_AUTHORIZED.json'
    writer.write(pending, {'cases': tail, 'episodes': plan['episodes'],
                          'operation_manifest_sha256': plan['operation_manifest_sha256'],
                          'source_files': files, 'model': manifest['model'], 'endpoint': manifest['endpoint'],
                          'egress_authorized': False, 'requests_sent': 0})
    review.write = writer.write
    frozen = review.freeze(pending, output)
    frozen.update(first_package=REUSED + 1, first_case=CASE, last_case=tail[-1]['case_id'],
                  reused=REUSED, total=previous.TOTAL, endpoint=manifest['endpoint'],
                  review_manifest_sha256=review.sha(output / 'manifest.json'))
    writer.write(source / 'scope.json', frozen)
    return frozen


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_command = commands.add_parser('prepare')
    for name in ('directory', 'source', 'output'):
        prepare_command.add_argument(name, type=Path)
    prepare_command.add_argument('--platform-notes', required=True, type=Path)
    execute_command = commands.add_parser('execute')
    execute_command.add_argument('output', type=Path)
    execute_command.add_argument('--reply-file', required=True, type=Path)
    finalize_command = commands.add_parser('finalize')
    finalize_command.add_argument('output', type=Path)
    finalize_command.add_argument('--adjudication', required=True, type=Path)
    args = parser.parse_args()
    writer = restart.ReceiptWriter()
    restart.protect_storage_reads()
    if args.command == 'prepare':
        notes = args.platform_notes.read_text().splitlines()
        if len(notes) != 2 or not all(notes):
            raise ValueError('Record both actual platform confirmation messages')
        result = prepare(args.directory.resolve(), args.source.resolve(), args.output.resolve(), notes, writer)
    else:
        # Reuse the verified runner with the exact new suffix and reused count.
        finish.REUSED = REUSED
        finish.FIRST_CASE = CASE
        finish.legacy.validate = review.validate = finish.validate
        if args.command == 'execute':
            result = finish.execute(args.output.resolve(), args.reply_file.read_text(), writer)
        else:
            result = finish.finalize(args.output.resolve(), writer, args.adjudication)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    writer.spool.rmdir()


if __name__ == '__main__':
    main()
