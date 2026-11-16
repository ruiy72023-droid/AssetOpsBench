"""Read-only accounting snapshot; no credentials, schema creation or halt resolution."""
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'artifacts/industrial/verl_single_route_20261109'


def main():
    control = Path('/opt/data/private/industrial-persistent/api_spending_control.json')
    cfg = json.loads(control.read_text())
    receipts = Path(cfg['receipt_directory'])
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        db.execute('BEGIN')
        snapshot = {}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            assert table.replace('_','').isalnum()
            cursor = db.execute('SELECT * FROM '+table)
            snapshot[table] = [dict(zip([c[0] for c in cursor.description], row)) for row in cursor]
        integrity = db.execute('PRAGMA integrity_check').fetchone()[0]
    assert integrity == 'ok'
    failures = []
    for row in snapshot['reservations']:
        path = receipts/(row['id']+'_reserved.json')
        if not path.exists():
            failures.append({'id':row['id'],'kind':'missing_reservation_receipt'})
            continue
        r = json.loads(path.read_text())
        if r['reservation_id'] != row['id']:
            failures.append({'id':row['id'],'kind':'reservation_identity_mismatch'})
    for row in snapshot['cash_reservations']:
        path = receipts/(row['reservation_id']+'_settled.json')
        if row['usage_upper_micro'] is not None:
            if not path.exists() or (json.loads(path.read_text()).get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') != row['usage_upper_micro']:
                # Older receipt schemas are reported explicitly, never rewritten.
                failures.append({'id':row['reservation_id'],'kind':'cash_receipt_requires_schema_reconciliation'})
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(receipts.glob('*.json'))}
    allowance = cfg['cash_budget']['id']
    cash = [r for r in snapshot['cash_reservations'] if r['allowance'] == allowance]
    used = sum(r['usage_upper_micro'] if r['usage_upper_micro'] is not None else r['reserved_micro'] for r in cash)
    report = {'mode':'read_only_no_requests_no_reset', 'control_sha256':hashlib.sha256(control.read_bytes()).hexdigest(),
        'paid_api_enabled':cfg['paid_api_enabled'],'integrity_check':integrity,
        'ledger_tables':snapshot,'receipt_sha256':hashes,'receipt_reconciliation_findings':failures,
        'cash_limit_micro_cny':cfg['cash_budget']['limit_micro_cny'],'usage_peak_upper_micro_cny':used,
        'unknown_cash_usage':sum(r['usage_upper_micro'] is None for r in cash),
        'platform_billed_amount_verified':False,
        'ordinary_requests_authorized':False,'historical_halts_retained':True}
    with (OUT/'spending_snapshot_v2.json').open('x') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'table_counts':{k:len(v) for k,v in snapshot.items()},'usage_peak_upper_cny':used/1e6,
                      'receipt_findings':len(failures),'unknown_cash_usage':report['unknown_cash_usage']}))


if __name__ == '__main__':main()
