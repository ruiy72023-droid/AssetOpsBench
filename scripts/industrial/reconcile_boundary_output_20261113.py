"""Resolve only the recorded 512-token length failure; preserve all old holds."""
import argparse,hashlib,json,sqlite3,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.boundary_output_halt import verify
from industrial_agent.spending import persist
from industrial_agent.spending_reconciliation import cleared_halt,require_financial_clearance

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--directory',default='glm_mismatched_pilot_20261113');parser.add_argument('--reservation-id',default='f38565cc41a84a9d86ab90c3a3b4192b');args=parser.parse_args()
 cfg=json.loads(Path('/opt/data/private/industrial-persistent/api_spending_control.json').read_text())
 directory=ROOT/'artifacts/industrial/control_boundary_recollection_20261111'/args.directory
 out=directory/'output_cap_reconciliation.json'
 if out.exists():raise ValueError('reconciliation already recorded; no replay')
 journal=Path(cfg['receipt_directory']);rid=args.reservation_id
 response=directory/(rid+'_response.json')
 files=[response,journal/(rid+'_reserved.json'),journal/(rid+'_settled.json')]
 proof={'reservation_id':rid,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 with sqlite3.connect(cfg['ledger_path']) as db:
  db.execute('BEGIN IMMEDIATE')
  before=db.execute('select * from reservations order by id').fetchall()
  if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise ValueError('inflight')
  if not verify(db,cfg,proof):raise ValueError('length failure evidence invalid')
  prior=db.execute('select receipt_path,receipt_sha256,status from batch_halt_resolutions where batch=?',(cfg['batch_id'],)).fetchone()
  if not prior or prior[2]!='invalidated':raise ValueError('unexpected prior resolution')
  raw=Path(prior[0]).read_bytes()
  if hashlib.sha256(raw).hexdigest()!=prior[1]:raise ValueError('prior receipt changed')
  data=json.loads(raw)
  halt=db.execute('select reason from halted_batches where batch=?',(cfg['batch_id'],)).fetchone()
  if not halt or halt[0]!=data['original_halt_reason']:raise ValueError('halt mismatch')
  new_id='halt_'+uuid.uuid4().hex
  data.update(reservation_id=new_id,time=time.time(),known_boundary_output_failures=data.get('known_boundary_output_failures',[])+[proof],previous_resolution_receipt={'path':prior[0],'sha256':prior[1]},basis='HTTP200/capped-output validation failure; full known usage preserved; no action produced; original paid control stays false',automatic_paid_enable=False)
  digest=persist(journal,data)
  path=journal/(new_id+'_halt_resolved.json')
  digest=hashlib.sha256(path.read_bytes()).hexdigest()
  db.execute("update batch_halt_resolutions set receipt_path=?,receipt_sha256=?,status='active' where batch=?",(str(path),digest,cfg['batch_id']))
  if not cleared_halt(db,cfg,halt[0]):raise ValueError('full historical resolution validation failed')
  require_financial_clearance(db,cfg)
  if before!=db.execute('select * from reservations order by id').fetchall():raise ValueError('reservations changed')
  result={'status':'known_output_cap_failure_reconciled','reservation_id':rid,'reported_tokens_retained':json.loads((journal/(rid+'_settled.json')).read_text())['reported_tokens'],'reservation_rows_unchanged':True,'historical_halt_unchanged':True,'original_paid_enabled':cfg['paid_api_enabled'],'resolution_path':str(path),'resolution_sha256':digest,'basis':'Known capped-output validation failure only; not a financial quota or account access failure.'}
  out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
