"""Rebuild supported receipt-backed accounting rows in an isolated copy only."""
import argparse, hashlib, json, shutil, sqlite3, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.spending_reconciliation import cleared_unknown, cleared_halt

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser();p.add_argument('--base',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--control',required=True,type=Path);args=p.parse_args()
 if args.output.exists():raise ValueError('preserve existing reconstructed ledger')
 cfg=json.loads(args.control.read_text());j=Path(cfg['receipt_directory']);shutil.copyfile(args.base,args.output);db=sqlite3.connect(args.output)
 try:
  db.executescript('''CREATE TABLE billing_reconciliations (reservation_id TEXT PRIMARY KEY,batch TEXT,receipt_path TEXT,receipt_sha256 TEXT,status TEXT);
CREATE TABLE batch_halt_resolutions (batch TEXT PRIMARY KEY,receipt_path TEXT,receipt_sha256 TEXT,status TEXT);
CREATE TABLE contract_probe_attempts (plan TEXT,case_id TEXT,reservation_id TEXT,PRIMARY KEY(plan,case_id));
CREATE TABLE cash_reservations (reservation_id TEXT PRIMARY KEY,allowance TEXT,reserved_micro INTEGER,usage_upper_micro INTEGER);
CREATE TABLE cash_allowances (id TEXT PRIMARY KEY,limit_micro INTEGER,policy_sha TEXT);
CREATE TABLE cash_halts (allowance TEXT PRIMARY KEY,reason TEXT);
CREATE TABLE cash_budget_migrations (migration_id TEXT PRIMARY KEY,allowance TEXT,old_limit INTEGER,new_limit INTEGER,old_policy_sha TEXT,new_policy_sha TEXT,status TEXT,receipt_path TEXT,receipt_sha TEXT);
CREATE TABLE task_envelopes (batch TEXT PRIMARY KEY,scope TEXT,status TEXT);''')
  for f in sorted(j.glob('*_billing_reconciled.json')):
   d=json.loads(f.read_text());db.execute('INSERT INTO billing_reconciliations VALUES (?,?,?,?,?)',(d['reservation_id'],d['batch'],str(f),digest(f),'active'))
  resolutions=[(json.loads(f.read_text()),f) for f in j.glob('*_halt_resolved.json')];d,f=max(resolutions,key=lambda x:x[0]['time']);db.execute('UPDATE halted_batches SET reason=? WHERE batch=?',(d['original_halt_reason'],d['batch']));db.execute('INSERT INTO batch_halt_resolutions VALUES (?,?,?,?)',(d['batch'],str(f),digest(f),'active'))
  proofs=[d.get('known_validation_failure')]+d.get('additional_known_validation_failures',[])
  for proof in filter(None,proofs):
   f=Path(proof['response_path']);assert digest(f)==proof['response_sha256'];x=json.loads(f.read_text());db.execute('INSERT INTO contract_probe_attempts VALUES (?,?,?)',(proof['old_plan_sha256'],x['case_id'],proof['reservation_id']))
  for key in ('known_roundtrip_json_failure','known_roundtrip_4096_json_failure'):
   proof=d[key];f=Path(proof['response_path']);assert digest(f)==proof['response_sha256'];x=json.loads(f.read_text());assert x['reservation_id']==proof['reservation_id'];db.execute('INSERT INTO contract_probe_attempts VALUES (?,?,?)',(proof['plan_sha256'],x['case_id'],proof['reservation_id']))
  assert all(cleared_unknown(db,cfg,rid) for rid in d['reservation_ids']);assert cleared_halt(db,cfg,d['original_halt_reason'])
  cash=[]
  for f in sorted(j.glob('*_reserved.json')):
   a=json.loads(f.read_text());q=a.get('cash_reservation')
   if q:
    b=json.loads((j/(a['reservation_id']+'_settled.json')).read_text());u=b.get('cash_usage');assert u and u['allowance']==q['id'] and u['reserved_micro_cny']==q['reserved_micro_cny'];cash.append((a['reservation_id'],q['id'],q['reserved_micro_cny'],u['usage_based_peak_upper_micro_cny'],u.get('halt_reason'),b['time']))
  db.executemany('INSERT INTO cash_reservations VALUES (?,?,?,?)',[r[:4] for r in cash]);fs=list(j.glob('*_cash_allowance_increase_activated.json'));assert len(fs)==1;f=fs[0];x=json.loads(f.read_text());assert x['cash_halt_cleared'] is False
  failures=sorted((r[5],r[4]) for r in cash if r[1]==x['allowance'] and r[4]);assert failures and failures[0][1]=='IncompleteResponseError';db.execute('INSERT INTO cash_allowances VALUES (?,?,?)',(x['allowance'],x['new_limit_micro'],x['new_policy_sha256']));db.execute('INSERT INTO cash_halts VALUES (?,?)',(x['allowance'],failures[0][1]));db.execute('INSERT INTO cash_budget_migrations VALUES (?,?,?,?,?,?,?,?,?)',(x['reservation_id'],x['allowance'],x['old_limit_micro'],x['new_limit_micro'],x['old_policy_sha256'],x['new_policy_sha256'],'active',str(f),digest(f)))
  events=[]
  for f in j.glob('task_*.json'):
   x=json.loads(f.read_text())
   if x.get('event') in ('owned','released'):events.append(x)
  assert {x['reservation_id'] for x in events if x['event']=='owned'}=={x['reservation_id'] for x in events if x['event']=='released'}
  latest={}
  for x in sorted(events,key=lambda x:x['time']):latest[x['batch']]=x
  assert all(x['event']=='released' for x in latest.values())
  for batch,x in latest.items():db.execute('INSERT INTO task_envelopes VALUES (?,?,?)',(batch,x['task_scope'],'released'))
  db.commit();assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  print(json.dumps({'status':'partial_isolated','prior_halt_verified':True,'cash_rows':len(cash),'task_receipts':len(events),'request_identities_restored':False,'active':False}))
 finally:db.close()
if __name__=='__main__':main()
