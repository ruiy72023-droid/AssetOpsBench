"""Close exactly one failed scoped envelope with verified durable evidence."""
import base64,hashlib,json,sqlite3,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.contract_probe import control_snapshot,sha
from industrial_agent.spending import SpendingBlocked,persist
from industrial_agent.spending_reconciliation import cleared_unknown,cleared_halt,verified_evidence
from industrial_agent.known_validation_halt import verify as verify_monitor,verify_workorder,verify_workorder_v2
from industrial_agent.roundtrip_halt_4096_20261110 import verify as verify_roundtrip,RID,PLAN,RAW
from industrial_agent.roundtrip_halt_20261110 import verify as verify_previous_roundtrip
P=ROOT/'artifacts/industrial/expert_roundtrip_continuation_20261110'
OUT=ROOT/'artifacts/industrial/expert_roundtrip_compact_20261110'
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def proof(cfg):
 d={'reservation_id':RID,'plan_sha256':PLAN,'raw_response_sha256':RAW};j=Path(cfg['receipt_directory'])
 for k,p in {'reserved':j/(RID+'_reserved.json'),'settled':j/(RID+'_settled.json'),'response':P/'env_rt_20261110_knowledge_02'/(RID+'_response.json'),'trace':Path('/opt/industrial-runtime/runs/env_rt_20261110_knowledge_02/knowledge.api.jsonl'),'terminal':P/'terminal.json'}.items():d[k+'_path']=str(p);d[k+'_sha256']=digest(p)
 return d

def audit(db,cfg):
 old={r[0]:tuple(r) for r in json.loads((P/'before_execution.json').read_text())['reservations']};current=db.execute('select id,batch,reserved,actual,status from reservations order by id').fetchall()
 if len(current)!=len(old)+3 or any(tuple(r)!=old[r[0]] for r in current if r[0] in old):raise SpendingBlocked('old reservation snapshot mismatch')
 new={r[0] for r in current}-set(old);journal=Path(cfg['receipt_directory']);found={};details=[]
 for role,run in [('knowledge','env_rt_20261110_knowledge_02')]:
  trace=Path('/opt/industrial-runtime/runs')/run/(role+'.api.jsonl')
  events=[json.loads(x) for x in trace.read_text().splitlines() if x];requests=[e for e in events if e.get('kind')=='request']
  if len(requests)!=3:raise SpendingBlocked('request count mismatch')
  for event in requests:
   rid=event['reservation_id'];a=json.loads((P/run/(rid+'_response.json')).read_text());raw=base64.b64decode(a['raw_response_base64'],validate=True);data=json.loads(raw);u=data['usage'];rs=json.loads((journal/(rid+'_reserved.json')).read_text());ss=json.loads((journal/(rid+'_settled.json')).read_text());row=next(x for x in current if x[0]==rid)
   if (rid not in new or rid in found or data!=a['data'] or hashlib.sha256(raw).hexdigest()!=a['raw_response_sha256'] or sha(event['payload'])!=a['body_sha256'] or data['model']!='glm-5.3-flash' or u['prompt_tokens']+u['completion_tokens']!=u['total_tokens'] or row[1:]!=(cfg['batch_id'],rs['reserved_tokens'],u['total_tokens'],'http_200') or rs['reservation_id']!=rid or ss['reservation_id']!=rid or ss['reported_tokens']!=u['total_tokens'] or ss['http_status']!=200 or ss['halt_reason']!=('JSONDecodeError' if rid==RID else None)):raise SpendingBlocked('request, response, ledger or receipt mismatch')
   if db.execute('select case_id from contract_probe_attempts where plan=? and reservation_id=?',(PLAN,rid)).fetchone()!=(role+'_'+str(event['request']),):raise SpendingBlocked('attempt identity mismatch')
   found[rid]=True;details.append({'id':rid,'role':role,'tokens':u['total_tokens'],'response_sha256':a['raw_response_sha256'],'reserved_receipt_sha256':digest(journal/(rid+'_reserved.json')),'settled_receipt_sha256':digest(journal/(rid+'_settled.json'))})
 if set(found)!=new or sum(x['tokens'] for x in details)!=30221:raise SpendingBlocked('new records mismatch')
 if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('in-flight reservation')
 return details

def resolve(cfg):
 if cfg['paid_api_enabled'] is not False or str(Path(cfg['ledger_path']).resolve()).startswith('/opt/data/private/'):raise SpendingBlocked('expected paused local ledger')
 journal=Path(cfg['receipt_directory']);p=proof(cfg);scope='expert_roundtrip:'+PLAN
 with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');details=audit(db,cfg)
  if not verify_roundtrip(db,cfg,p):raise SpendingBlocked('roundtrip failure proof invalid')
  if db.execute('select scope,status from task_envelopes where batch=?',(cfg['batch_id'],)).fetchone()!=(scope,'active'):raise SpendingBlocked('unexpected envelope')
  prior=db.execute('select receipt_path,receipt_sha256,status from batch_halt_resolutions where batch=?',(cfg['batch_id'],)).fetchone();halt=db.execute('select reason from halted_batches where batch=?',(cfg['batch_id'],)).fetchone()
  if not prior or prior[2]!='invalidated' or not halt:raise SpendingBlocked('invalidated resolution or halt missing')
  previous=verified_evidence(prior[0],prior[1]);known=previous['known_validation_failure'];additional=previous['additional_known_validation_failures'];ids=previous['reservation_ids'];old_roundtrip=previous['known_roundtrip_json_failure']
  if previous['original_halt_reason']!=halt[0] or len(additional)!=2 or not verify_monitor(db,cfg,known) or not verify_workorder(db,cfg,additional[0]) or not verify_workorder_v2(db,cfg,additional[1]) or not verify_previous_roundtrip(db,cfg,old_roundtrip) or not ids or any(not cleared_unknown(db,cfg,i) for i in ids):raise SpendingBlocked('historical proof mismatch')
  new_id='halt_'+uuid.uuid4().hex;path=journal/(new_id+'_halt_resolved.json');event={'event':'halt_resolved','reservation_id':new_id,'batch':cfg['batch_id'],'original_halt_reason':halt[0],'reservation_ids':ids,'known_validation_failure':known,'additional_known_validation_failures':additional,'known_roundtrip_json_failure':old_roundtrip,'known_roundtrip_4096_json_failure':p,'previous_resolution_receipt':{'path':prior[0],'sha256':prior[1]},'basis':'known response usage and failed JSON retained; no verdict changed','automatic_paid_enable':False,'time':time.time()};h=hashlib.sha256(json.dumps(event,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
  db.execute("update batch_halt_resolutions set receipt_path=?,receipt_sha256=?,status='preparing' where batch=?",(str(path),h,cfg['batch_id']))
 persist(journal,event)
 if verified_evidence(path,h)!=event:raise SpendingBlocked('resolution readback mismatch')
 with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');audit(db,cfg)
  if not verify_roundtrip(db,cfg,p):raise SpendingBlocked('failure evidence changed')
  if db.execute("update batch_halt_resolutions set status='active' where batch=? and receipt_path=? and receipt_sha256=? and status='preparing'",(cfg['batch_id'],str(path),h)).rowcount!=1 or not cleared_halt(db,cfg,halt[0]):raise SpendingBlocked('resolution activation failed')
 # Close ownership only after all requests have settled and the halt is resolved.
 identity='task_'+hashlib.sha256((cfg['batch_id']+scope).encode()).hexdigest();release={'event':'released','reservation_id':identity,'batch':cfg['batch_id'],'task_scope':scope,'reason':'known failure reconciled; no replay','time':time.time()};persist(journal,release)
 with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');audit(db,cfg)
  if not cleared_halt(db,cfg,halt[0]):raise SpendingBlocked('clearance changed before release')
  if db.execute("update task_envelopes set status='released' where batch=? and scope=? and status='active'",(cfg['batch_id'],scope)).rowcount!=1:raise SpendingBlocked('envelope release failed')
 result={'status':'reconciled_and_envelope_released','requests':details,'total_tokens':sum(x['tokens'] for x in details),'resolution_path':str(path),'resolution_sha256':h,'old_reservations_preserved':True,'old_failure_retained':True,'ordinary_paid':False};OUT.mkdir(exist_ok=True);(OUT/'reconciliation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');return result
if __name__=='__main__':print(json.dumps(resolve(control_snapshot()[0]),ensure_ascii=False))
