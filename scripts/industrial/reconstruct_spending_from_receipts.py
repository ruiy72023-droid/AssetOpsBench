"""Build an isolated, fail-closed accounting reconstruction from durable receipts.

This is not an active ledger: request identities and all historical gate state
cannot be recovered from reservation receipts alone. It never enables API use.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def reconstruct(receipts, output, confirmation):
    if output.exists():
        raise ValueError('refusing to overwrite existing reconstruction')
    events = {}
    hashes = {}
    for path in sorted(receipts.glob('*.json')):
        raw = path.read_bytes()
        item = json.loads(raw)
        event, rid = item.get('event'), item.get('reservation_id')
        if not isinstance(event, str) or not isinstance(rid, str):
            raise ValueError(f'invalid receipt {path.name}')
        key = (rid, event)
        if key in events:
            raise ValueError(f'duplicate receipt event {key}')
        events[key] = item
        hashes[path.name] = hashlib.sha256(raw).hexdigest()
    reservations = {rid: e for (rid, event), e in events.items() if event == 'reserved'}
    settlements = {rid: e for (rid, event), e in events.items() if event == 'settled'}
    if not reservations or set(reservations) != set(settlements):
        raise ValueError('reservation/settlement receipts are incomplete')
    unknown_429 = set()
    for rid, reserved in reservations.items():
        settled = settlements[rid]
        if reserved['batch'] != settled['batch'] or reserved['reserved_tokens'] < 0:
            raise ValueError('inconsistent reservation')
        if settled.get('reported_tokens') is None and settled.get('http_status') == 429:
            unknown_429.add(rid)
    if set(confirmation['reservation_ids']) != unknown_429 or not confirmation.get('user_confirmed_zero'):
        raise ValueError('user confirmation must bind exactly the unknown 429 receipts')
    output.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(output) as db:
        db.executescript('''
        CREATE TABLE reservations(id TEXT PRIMARY KEY,batch TEXT,reserved INTEGER,actual INTEGER,status TEXT);
        CREATE TABLE halted_batches(batch TEXT PRIMARY KEY,reason TEXT);
        CREATE TABLE receipt_hashes(filename TEXT PRIMARY KEY,sha256 TEXT);
        CREATE TABLE user_confirmations(reservation_id TEXT PRIMARY KEY,reported_zero INTEGER,source TEXT);
        CREATE TABLE recovery_gaps(name TEXT PRIMARY KEY,detail TEXT);
        ''')
        for rid, reserved in reservations.items():
            settled = settlements[rid]
            # Preserve original null usage; user confirmation is a separate record.
            status = 'http_' + str(settled['http_status']) if settled.get('http_status') is not None else 'unknown_response'
            db.execute('INSERT INTO reservations VALUES (?,?,?,?,?)',
                       (rid, reserved['batch'], reserved['reserved_tokens'], settled.get('reported_tokens'), status))
        db.executemany('INSERT INTO receipt_hashes VALUES (?,?)', sorted(hashes.items()))
        for rid in sorted(unknown_429):
            db.execute('INSERT INTO user_confirmations VALUES (?,?,?)', (rid, 0, confirmation['source']))
        for batch in sorted({r['batch'] for r in reservations.values()}):
            db.execute('INSERT INTO halted_batches VALUES (?,?)', (batch, 'isolated_reconstruction_not_authorized'))
        db.executemany('INSERT INTO recovery_gaps VALUES (?,?)', [
            ('request_identities', 'Reservation receipts do not contain complete request scope and identity.'),
            ('historical_gate_tables', 'Halt resolutions, cash/quota, probe and task states need independent reconciliation.'),
            ('active_status', 'Isolation only; never use as active ledger without independent acceptance.')])
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('reconstruction integrity check failed')
    return {'status': 'isolated_fail_closed', 'reservations': len(reservations),
            'user_confirmed_zero_429': len(unknown_429), 'receipt_files': len(hashes),
            'request_identity_restored': False, 'active_ledger': False}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--receipts', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--confirmation', type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(reconstruct(args.receipts, args.output, json.loads(args.confirmation.read_text())), ensure_ascii=False))


if __name__ == '__main__':
    main()
