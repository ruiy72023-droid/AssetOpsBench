"""Finite, serial live-expert diagnostic with real project simulation tools.

Dedicated authorization and shared local ledger; ordinary paid remains paused.
No model-proposed business operation is executed and no old run is resumed.
"""
import base64,copy,fcntl,hashlib,json,os,sqlite3,sys,time,uuid
from pathlib import Path
import httpx,jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.api_config import MODELS,API,endpoint_for_model
from industrial_agent.api_sizing import input_bytes
from industrial_agent.account_quota import validate as validate_quota
from industrial_agent.contract_probe import control_snapshot,sha
from industrial_agent.provider import credential,decode,read_usage
from industrial_agent.spending import SpendingBlocked,_reserve_controlled,settle,persist
from industrial_agent.spending_reconciliation import require_financial_clearance

OUT=ROOT/'artifacts/industrial/expert_roundtrip_knowledge_blind_v2_20261110'
LOCK=Path('/opt/industrial-runtime/expert_roundtrip_knowledge_blind_v2_20261110.lock')
MAX_INPUT=64000;MAX_OUTPUT=4096;MAX_CALLS=8;ENVELOPE=8*(MAX_INPUT+4096)
ROLES=['monitoring','knowledge','workorder']
ROLE_OUTPUT={'monitoring':2048,'knowledge':4096,'workorder':2048}


def file_sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def save_new(p,obj):
 with Path(p).open('x',encoding='utf8') as f:json.dump(obj,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
 if read(p)!=obj:raise SpendingBlocked('durable readback failed')


def admit(cfg,scope):
 journal=Path(cfg['receipt_directory']);ledger=Path(cfg['ledger_path']);identity='task_'+hashlib.sha256((cfg['batch_id']+scope).encode()).hexdigest()
 if not ledger.exists() or str(ledger.resolve()).startswith('/opt/data/private/'):raise SpendingBlocked('existing local ledger required')
 with sqlite3.connect(ledger,timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');require_financial_clearance(db,cfg)
  if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('inflight reservation')
  owner=db.execute('select scope,status from task_envelopes where batch=?',(cfg['batch_id'],)).fetchone()
  if owner and owner[1]!='released':raise SpendingBlocked('another envelope owns batch')
  count,used=db.execute('select count(*),coalesce(sum(coalesce(actual,reserved)),0) from reservations where batch=?',(cfg['batch_id'],)).fetchone()
  if count+MAX_CALLS>cfg['max_calls'] or used+ENVELOPE>cfg['batch_token_limit']:raise SpendingBlocked('complete shared diagnostic envelope unavailable')
  db.execute("insert into task_envelopes values (?,?,?) on conflict(batch) do update set scope=excluded.scope,status=excluded.status",(cfg['batch_id'],scope,'preparing'))
 persist(journal,{'event':'owned','reservation_id':identity,'batch':cfg['batch_id'],'task_scope':scope,'call_envelope':MAX_CALLS,'token_envelope':ENVELOPE,'time':time.time(),'purpose':'knowledge_compact_real_expert_roundtrip'})
 with sqlite3.connect(ledger,timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');changed=db.execute("update task_envelopes set status='active' where batch=? and scope=? and status='preparing'",(cfg['batch_id'],scope)).rowcount
  if changed!=1:raise SpendingBlocked('envelope activation mismatch')


def release(cfg,scope):
 identity='task_'+hashlib.sha256((cfg['batch_id']+scope).encode()).hexdigest()
 persist(Path(cfg['receipt_directory']),{'event':'released','reservation_id':identity,'batch':cfg['batch_id'],'task_scope':scope,'time':time.time()})
 with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');changed=db.execute("update task_envelopes set status='released' where batch=? and scope=? and status='active'",(cfg['batch_id'],scope)).rowcount
  if changed!=1:raise SpendingBlocked('envelope release mismatch')


BLINDED_CODES=('SYN_CONDENSER_FOULING','SYN_CONDENSER_OBSTRUCTION')

def blind_knowledge_request(messages,options):
 """Remove only diagnostic result-code hints before sending any knowledge turn.

 Original full evidence remains intact. If a tool/state/history contains a code,
 stop before reservation rather than censor source content. Actual production
 validation remains in place; this narrower final schema omits an optional field.
 """
 messages=copy.deepcopy(messages);options=copy.deepcopy(options)
 if not messages or messages[0].get('role')!='system':raise SpendingBlocked('expected expert system prompt')
 text=messages[0]['content'];prefix='When done return ONLY a JSON object matching ExpertResult: ';start=text.find(prefix)
 if start<0:raise SpendingBlocked('unknown prompt structure')
 offset=start+len(prefix);schema,end=json.JSONDecoder().raw_decode(text[offset:]);hyp=schema['$defs']['Hypothesis'];field=hyp['properties'].pop('verification_code',None)
 if not field or 'verification_code' in hyp.get('required',[]):raise SpendingBlocked('optional code schema mismatch')
 text=text[:offset]+json.dumps(schema,ensure_ascii=False)+text[offset+end:]
 original='copy its finding_code into verification_code and its verified_claim verbatim into claim.'
 if original not in text:raise SpendingBlocked('expected verification guidance missing')
 text=text.replace(original,'do not report a verified cause without an actual inspection receipt.')
 messages[0]['content']=text
 finals=[t for t in options.get('tools',[]) if t.get('function',{}).get('name')=='submit_expert_result']
 if len(finals)!=1:raise SpendingBlocked('missing exact final tool')
 hyp=finals[0]['function']['parameters']['$defs']['Hypothesis'];field=hyp['properties'].pop('verification_code',None)
 if not field or 'verification_code' in hyp.get('required',[]):raise SpendingBlocked('optional tool code schema mismatch')
 if any(code in json.dumps({'messages':messages,'options':options},ensure_ascii=False) for code in BLINDED_CODES):raise SpendingBlocked('inspection code in state, evidence or prior messages; no request sent')
 return messages,options


class ScopedProvider:
 backend='api'
 def __init__(self,role,trace,cfg,scope,plan_sha,artifact):
  self.role=role;self.trace=trace;self.trace.touch(exist_ok=True);self.cfg=cfg;self.scope=scope;self.plan_sha=plan_sha;self.artifact=artifact;self.model=MODELS['experts'];self.max_tokens=ROLE_OUTPUT[role];self.calls=0;self.last_usage=None;self.last_request_sent=False
 def event(self,x):
  with self.trace.open('a') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n');f.flush()
 def chat(self,messages,**options):
  self.last_request_sent=False;self.last_usage=None;purpose=options.pop('_purpose',None);scope=options.pop('_task_scope',None)
  if purpose!='expert_'+self.role or scope!=self.scope or self.calls>=8:raise SpendingBlocked('role, task scope, or 8-call limit mismatch')
  if self.cfg['paid_api_enabled'] is not False:raise SpendingBlocked('ordinary paid must remain paused')
  if self.role!='knowledge':raise SpendingBlocked('blind scope is knowledge only')
  messages,options=blind_knowledge_request(messages,options)
  body={'model':self.model,'messages':messages,'max_tokens':self.max_tokens,'stream':False,'temperature':0,**API['generation'],**options}
  if body.get('thinking')!={'type':'enabled'} or body.get('reasoning_effort')!='max' or body.get('tool_choice')!='auto' or body.get('max_tokens')!=self.max_tokens:raise SpendingBlocked('generation contract mismatch')
  size=input_bytes(messages,{k:v for k,v in body.items() if k!='messages'})
  if size>MAX_INPUT:raise SpendingBlocked('input exceeds fixed 64000-byte bound')
  key=credential(self.model);case_id=self.role+'_'+str(self.calls+1);self.calls+=1
  reservation=_reserve_controlled(self.cfg,self.model,size,self.max_tokens,messages,body,purpose='scoped_expert_roundtrip',request_scope='expert_roundtrip:'+self.plan_sha,task_scope=self.scope,probe={'plan_sha256':self.plan_sha,'case_id':case_id,'max_calls':MAX_CALLS,'reservation_limit':ENVELOPE})
  self.event({'kind':'request','request':self.calls,'payload':body,'reservation_id':reservation['id']});status=None;failure=None
  try:
   with httpx.Client(timeout=300,transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False) as client:
    self.last_request_sent=True;response=client.post(endpoint_for_model(self.model),headers={'Authorization':'Bearer '+key},json=body)
   status=response.status_code
   if str(response.request.url)!=endpoint_for_model(self.model) or sha(json.loads(response.request.content))!=sha(body):raise ValueError('wire body mismatch')
   if status!=200:raise RuntimeError('http_'+str(status))
   if key.encode() in response.content:raise ValueError('sensitive response cannot be persisted')
   data=response.json();self.last_usage=read_usage(data)
   record={'role':self.role,'case_id':case_id,'reservation_id':reservation['id'],'body_sha256':sha(body),'raw_response_sha256':hashlib.sha256(response.content).hexdigest(),'raw_response_base64':base64.b64encode(response.content).decode(),'data':data}
   save_new(self.artifact/(reservation['id']+'_response.json'),record)
   if data.get('model')!=self.model or self.last_usage is None or self.last_usage['completion_tokens']>self.max_tokens:raise ValueError('model identity or usage contract failed')
   message,usage=decode(data);calls=message.get('tool_calls') or []
   offered={t['function']['name']:t['function']['parameters'] for t in body['tools']}
   if any(c['function']['name'] not in offered for c in calls):raise ValueError('tool outside role scope')
   if any(c['function']['name'].startswith('execute_') for c in calls):raise ValueError('execution tool forbidden in this diagnostic')
   if any(c['function']['name']=='submit_expert_result' for c in calls) and len(calls)!=1:raise ValueError('final tool must be alone')
   for c in calls:jsonschema.validate(json.loads(c['function']['arguments']),offered[c['function']['name']])
   self.event({'kind':'response','request':self.calls,'validated_usage':usage,'response_model':data['model'],'data':data})
   return message,usage
  except Exception as e:
   failure=type(e).__name__;self.event({'kind':'failure','request':self.calls,'error_kind':failure,'validated_usage':self.last_usage});raise
  finally:
   result=settle(reservation,self.last_usage,status,failure_reason=failure)
   if result.get('halt_reason') and failure is None:raise SpendingBlocked('settlement halted')


class NeverCoordinator:
 backend='local';max_tokens=512
 def chat(self,*a,**kw):raise AssertionError('coordinator API forbidden')


def verify_result(runtime,role,result):
 state=runtime.state();trace=[json.loads(line) for line in runtime.trace_path.read_text().splitlines()]
 calls=[x['name'] for x in trace if x.get('kind')=='tool_result' and x.get('role')==role]
 evidence=state['evidence'];ids=result.get('evidence_ids',[])
 if not ids or any(i not in evidence for i in ids):raise ValueError('final result must cite actual persisted evidence')
 if role=='monitoring' and 'sim_read_state' not in calls:raise ValueError('monitoring did not read actual device state')
 if role=='knowledge' and not {'search_fault_docs','read_evidence'}.issubset(calls):raise ValueError('knowledge did not retrieve and read actual sources')
 if role=='knowledge':
  from industrial_agent.compact_knowledge_gate_20261110 import validate
  validate(result,trace)
 if role=='workorder':
  if not {'list_workorders','propose_workorder'}.issubset(calls) or not state.get('proposal') or state.get('approval') or state.get('operations'):raise ValueError('workorder proposal/approval boundary missing')
  resp=runtime.wo.client.post('_find',json={'selector':{'assetnum':state['asset_id']},'limit':100});resp.raise_for_status()
  if resp.json()['docs']:raise ValueError('unexpected workorder write')
 if any(x.get('kind')=='tool_rejected' for x in trace):raise ValueError('rejected tool proposal')
 return {'role':role,'tool_results':calls,'evidence_ids':ids,'proposal':state.get('proposal') if role=='workorder' else None,'approval':state.get('approval'),'operations':state.get('operations'),'budget':state['budget'],'result':result,'run_id':runtime.env.run_id,'scope':'actual synthetic environment, user-facing result still independently reviewable'}


def main():
 from industrial_agent.environment.run import RunEnvironment
 from industrial_agent.runtime import Runtime
 from industrial_agent.rag.client import RagClient
 plan=read(OUT/'plan.json');auth=read(OUT/'authorization.json');plan_sha=sha(plan)
 if (auth.get('approved') is not True or auth.get('plan_sha256')!=plan_sha or auth.get('runner_sha256')!=file_sha(__file__) or auth.get('max_calls')!=MAX_CALLS or auth.get('reservation_limit')!=ENVELOPE or auth.get('expires_unix',0)<=time.time()):raise SpendingBlocked('exact bounded roundtrip authorization missing')
 from checkpoint_episode import save_episode_checkpoint
 cfg,control_sha=control_snapshot()
 if cfg['paid_api_enabled'] is not False or cfg['max_inflight']!=1 or control_sha!=plan['control_sha256']:raise SpendingBlocked('control changed')
 validate_quota(cfg)
 for name,h in plan['source_sha256'].items():
  if file_sha(ROOT/name)!=h:raise SpendingBlocked('source changed: '+name)
 if (OUT/'run_started.json').exists():raise SpendingBlocked('previous run exists; reconcile and never auto-restart')
 for case in plan['cases']:
  if (Path('/opt/industrial-runtime/runs')/case['run_id']).exists():raise SpendingBlocked('fresh namespace already exists; never reset')
 LOCK.parent.mkdir(parents=True,exist_ok=True)
 with LOCK.open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError as e:raise SpendingBlocked('another runner holds the lock') from e
  scope='expert_roundtrip:'+plan_sha;admit(cfg,scope);save_new(OUT/'run_started.json',{'plan_sha256':plan_sha,'scope':scope,'time':time.time(),'max_calls':MAX_CALLS,'reserved_units':ENVELOPE})
  rag=None;rows=[];error=None
  try:
   for case in plan['cases']:
    run_id=case['run_id'];env=RunEnvironment(run_id)
    if case['role']=='knowledge':rag=RagClient(device='cuda:0',log_path=str(Path('/opt/industrial-training')/'expert_roundtrip_rag_20261110.log'))
    store,sim=env.initialize(case['scenario']);store.close();sim.close()
    artifact=OUT/run_id;artifact.mkdir(exist_ok=False)
    providers={r:ScopedProvider(r,env.root/(r+'.api.jsonl'),cfg,scope,plan_sha,artifact) for r in ROLES};providers['coordinator']=NeverCoordinator()
    class StopOnFirstErrorRuntime(Runtime):
     def event(self,kind,**data):
      super().event(kind,**data)
      if kind in {'tool_rejected','expert_result_rejected'}:raise SpendingBlocked('diagnostic stops on first rejected result')
     def execute_tool(self,*args,**kwargs):
      try:return super().execute_tool(*args,**kwargs)
      except Exception as e:raise SpendingBlocked('diagnostic stops on first tool error') from e
    runtime=StopOnFirstErrorRuntime(run_id,rag=rag,providers=providers)
    try:
     runtime.bootstrap_task(case['goal'],case['kind'],case['permissions'],structured_intent={'asset_id':'SIM_CHILLER_01','goal':case['goal'],'kind':case['kind'],'constraints':['synthetic_only']})
     runtime.meter.task_scope=scope;runtime.meter.remote_envelope_checked=True;runtime.meter.envelope_control=cfg
     result=runtime.expert(case['role'],case['instruction']);summary=verify_result(runtime,case['role'],result)
     state=runtime.state();runtime.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,lifecycle='WAITING_EXTERNAL',outcome={'reason':'scoped expert diagnostic complete; full task not executed'})
     runtime.store.backup(env.root/'roundtrip_checkpoint.sqlite');save_new(artifact/'result.json',summary);rows.append(summary)
    finally:runtime.close()
    save_episode_checkpoint(run_id,artifact/'checkpoint')
  except Exception as e:error={'kind':type(e).__name__,'message':str(e)[:500]}
  finally:
   if rag:rag.close()
  if error is None:release(cfg,scope)
  save_new(OUT/'terminal.json',{'plan_sha256':plan_sha,'results':rows,'error':error,'envelope_released':error is None,'stop_on_first_error':True,'formal_calibration_accepted':False,'semantic_review_required':True})
  print(json.dumps({'completed_roles':[x['role'] for x in rows],'error':error,'envelope_released':error is None},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
