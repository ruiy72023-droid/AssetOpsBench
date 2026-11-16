"""Read-only audit of an isolated reconstructed ledger against durable receipts."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.spending_reconciliation import cleared_halt,cleared_unknown

def main():
 p=argparse.ArgumentParser();p.add_argument('--ledger',required=True,type=Path);p.add_argument('--control',required=True,type=Path);p.add_argument('--output',required=True,type=Path);args=p.parse_args()
 if args.output.exists():raise ValueError('preserve existing audit result')
 cfg=json.loads(args.control.read_text()); journal=Path(cfg['receipt_directory']);db=sqlite3.connect('file:'+str(args.ledger.resolve())+'?mode=ro',uri=True)
 try:
  assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  rows=db.execute('SELECT id,batch,reserved,actual,status FROM reservations').fetchall();assert rows
  for rid,batch,reserved,actual,status in rows:
   a=json.loads((journal/(rid+'_reserved.json')).read_text());b=json.loads((journal/(rid+'_settled.json')).read_text());assert (batch,reserved,actual,status)==(a['batch'],a['reserved_tokens'],b.get('reported_tokens'),'http_'+str(b['http_status']))
  cashrows=db.execute('SELECT reservation_id,allowance,reserved_micro,usage_upper_micro FROM cash_reservations').fetchall()
  for rid,allowance,reserved,actual in cashrows:
   a=json.loads((journal/(rid+'_reserved.json')).read_text())['cash_reservation'];b=json.loads((journal/(rid+'_settled.json')).read_text())['cash_usage'];assert (allowance,reserved,actual)==(a['id'],a['reserved_micro_cny'],b['usage_based_peak_upper_micro_cny'])
  halt=db.execute('SELECT reason FROM halted_batches WHERE batch=?',(cfg['batch_id'],)).fetchone()[0];assert cleared_halt(db,cfg,halt)
  unknown=[r[0] for r in rows if r[3] is None];assert all(cleared_unknown(db,cfg,r) for r in unknown)
  confirmed=db.execute('SELECT COUNT(*) FROM user_confirmations WHERE reported_zero=0').fetchone()[0]
  is_configured_ledger=args.ledger.resolve()==Path(cfg['ledger_path']).resolve()
  result={'status':'partial_evidence_checks_passed','ledger_sha256':hashlib.sha256(args.ledger.read_bytes()).hexdigest(),'reservation_pairs_verified':len(rows),'prior_halt_proof_verified':True,'cash_rows_verified':len(cashrows),'unknown_original_usage_count':len(unknown),'user_confirmed_zero_429':confirmed,'request_scope_restored':False,'active_ledger':is_configured_ledger,'ordinary_api_enabled':cfg.get('paid_api_enabled') is True}
 finally:db.close()
 args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
if __name__=='__main__':main()
