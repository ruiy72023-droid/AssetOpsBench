"""Recover missing local accounting from a checkpoint and every durable receipt.

Preserve historical gaps/halts. This does not enable the ordinary API lane or
claim recovery of identities absent from receipts. New work still needs its
own exact operation scope and replay guards.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def restore(checkpoint, journal, destination, output):
    assert not destination.exists(), 'Never overwrite a live ledger'
    assert not output.exists(), 'Preserve prior recovery report'
    events = {}
    hashes = {}
    for path in sorted(journal.glob('*.json')):
        item = json.loads(path.read_text())
        key = (item['reservation_id'], item['event'])
        assert key not in events, 'Duplicate receipt event'
        events[key] = item
        hashes[path.name] = sha(path)
    reserved = {rid: item for (rid, event), item in events.items() if event == 'reserved'}
    settled = {rid: item for (rid, event), item in events.items() if event == 'settled'}
    assert reserved and reserved.keys() == settled.keys(), 'Unsettled/missing request receipts'
    destination.parent.mkdir(parents=True, exist_ok=True)
    candidate = destination.with_name(destination.name + '.candidate')
    assert not candidate.exists(), 'Inspect earlier recovery attempt first'
    with sqlite3.connect('file:' + str(checkpoint) + '?mode=ro', uri=True) as source:
        assert source.execute('pragma integrity_check').fetchone()[0] == 'ok'
        with sqlite3.connect(candidate) as db:
            source.backup(db)
    with sqlite3.connect(candidate) as db:
        db.execute('PRAGMA synchronous=FULL')
        old_count = db.execute('select count(*) from reservations').fetchone()[0]
        old_gaps = db.execute('select * from recovery_gaps').fetchall()
        db.execute('create table if not exists operation_accounting (reservation_id text primary key,operation_id text,model text,usage_json text)')
        for rid, item in reserved.items():
            end = settled[rid]
            assert item['batch'] == end['batch']
            row = (rid, item['batch'], item['reserved_tokens'], end.get('reported_tokens'),
                   'http_' + str(end['http_status']) if end.get('http_status') is not None else 'unknown_response')
            previous = db.execute('select * from reservations where id=?', (rid,)).fetchone()
            if previous is None:
                db.execute('insert into reservations values (?,?,?,?,?)', row)
            else:
                assert previous == row, 'Checkpoint contradicts receipt: ' + rid
            cash = item.get('cash_reservation')
            if cash:
                actual = end['cash_usage']
                cashrow = (rid, cash['id'], cash['reserved_micro_cny'], actual['usage_based_peak_upper_micro_cny'])
                previous = db.execute('select * from cash_reservations where reservation_id=?', (rid,)).fetchone()
                if previous is None:
                    db.execute('insert into cash_reservations values (?,?,?,?)', cashrow)
                else:
                    assert previous == cashrow, 'Cash receipt mismatch'
            assert not item.get('account_point_reservations'), 'Point ledger needs separate reconstruction'
            operation = events.get((rid, 'operation_usage'))
            if operation:
                assert operation['operation_id'] == item['operation_id']
                db.execute('insert into operation_accounting values (?,?,?,?)',
                           (rid, operation['operation_id'], item['model'], json.dumps(operation['usage'], ensure_ascii=False)))
            if end.get('halt_reason'):
                db.execute('insert or ignore into halted_batches values (?,?)', (item['batch'], end['halt_reason']))
        for filename, digest in hashes.items():
            previous = db.execute('select sha256 from receipt_hashes where filename=?', (filename,)).fetchone()
            assert previous is None or previous[0] == digest, 'Historical receipt changed'
            db.execute('insert or ignore into receipt_hashes values (?,?)', (filename, digest))
        assert db.execute('select count(*) from reservations').fetchone()[0] == len(reserved)
        assert db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0] == 0
        assert db.execute('select * from recovery_gaps').fetchall() == old_gaps
        assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'
        report = {'status': 'reconciled_checkpoint_plus_receipts_exact_new_operations_only',
                  'checkpoint': str(checkpoint), 'checkpoint_sha256': sha(checkpoint),
                  'checkpoint_reservations': old_count, 'reservation_pairs': len(reserved),
                  'receipt_files': len(hashes), 'newly_recovered_reservations': len(reserved) - old_count,
                  'cash_rows': db.execute('select count(*) from cash_reservations').fetchone()[0],
                  'unknown_historical_usage_retained': db.execute('select count(*) from reservations where actual is null').fetchone()[0],
                  'historical_gaps_retained': old_gaps, 'old_identities_complete': False,
                  'ordinary_api_enabled': False, 'new_api_calls': 0,
                  'source_sha256': sha(__file__), 'destination': str(destination)}
    candidate.replace(destination)
    report['restored_ledger_sha256'] = sha(destination)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for arg in ['checkpoint', 'journal', 'destination', 'output']:
        p.add_argument('--' + arg, required=True, type=Path)
    args = p.parse_args()
    print(json.dumps(restore(args.checkpoint, args.journal, args.destination, args.output), ensure_ascii=False))
