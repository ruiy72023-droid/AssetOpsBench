"""Resolve one evidenced, known-usage malformed response; never zero its usage."""
import argparse,hashlib,json,sqlite3,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.boundary_output_halt import verify
from industrial_agent.spending import persist
from industrial_agent.spending_reconciliation import cleared_halt,require_financial_clearance

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--directory',default='data_diversity_revision_20261113/teacher_pilot_v4_20261114/case_01');parser.add_argument('--reservation-id',default='18c8ac4aa2f449b4b106eaf4952935b0');args=parser.parse_args()
 cfg=json.loads(Path('/opt/data/private/industrial-persistent/api_spending_control.json').read_text())
 directory=ROOT/'artifacts/industrial'/args.directory
 out=directory/'malformed_arguments_reconciliation.json'
 if out.exists():raise ValueError('reconciliation already recorded; no replay')
 journal=Path(cfg['receipt_directory']);rid=args.reservation_id
 response=directory/(rid+'_response.json')
 files=[response,journal/(rid+'_reserved.json'),journal/(rid+'_settled.json')]
 proof={'failure_kind':'known_malformed_arguments_8192_v1','reservation_id':rid,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 with sqlite3.connect(cfg['ledger_path']) as db:
  db.execute('BEGIN IMMEDIATE')
  before=db.execute('select * from reservations order by id').fetchall()
  if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise ValueError('inflight')
  if not verify(db,cfg,proof):raise ValueError('known malformed-argument evidence invalid')
  prior=db.execute('select receipt_path,receipt_sha256,status from batch_halt_resolutions where batch=?',(cfg['batch_id'],)).fetchone()
  if not prior or prior[2]!='invalidated':raise ValueError('unexpected prior resolution')
  raw=Path(prior[0]).read_bytes()
  if hashlib.sha256(raw).hexdigest()!=prior[1]:raise ValueError('prior receipt changed')
  data=json.loads(raw)
  halt=db.execute('select reason from halted_batches where batch=?',(cfg['batch_id'],)).fetchone()
  if not halt or halt[0]!=data['original_halt_reason']:raise ValueError('halt mismatch')
  new_id='halt_'+uuid.uuid4().hex
  data.update(reservation_id=new_id,time=time.time(),known_boundary_output_failures=data.get('known_boundary_output_failures',[])+[proof],previous_resolution_receipt={'path':prior[0],'sha256':prior[1]},basis='HTTP200/known malformed-tool JSON response; full known usage preserved; no tool exposed by that response; original paid control stays false',automatic_paid_enable=False)
  digest=persist(journal,data)
  path=journal/(new_id+'_halt_resolved.json')
  digest=hashlib.sha256(path.read_bytes()).hexdigest()
  db.execute("update batch_halt_resolutions set receipt_path=?,receipt_sha256=?,status='active' where batch=?",(str(path),digest,cfg['batch_id']))
  if not cleared_halt(db,cfg,halt[0]):raise ValueError('full historical resolution validation failed')
  require_financial_clearance(db,cfg)
  if before!=db.execute('select * from reservations order by id').fetchall():raise ValueError('reservations changed')
  result={'status':'known_malformed_arguments_failure_reconciled','reservation_id':rid,'reported_tokens_retained':json.loads((journal/(rid+'_settled.json')).read_text())['reported_tokens'],'reservation_rows_unchanged':True,'historical_halt_unchanged':True,'original_paid_enabled':cfg['paid_api_enabled'],'resolution_path':str(path),'resolution_sha256':digest,'basis':'Known fully settled malformed-tool response only; not an unknown-cost, quota or account access error.'}
  out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
