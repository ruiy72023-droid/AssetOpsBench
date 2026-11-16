"""Finite, serial live-expert diagnostic with real project simulation tools.

Dedicated authorization and shared local ledger; ordinary paid remains paused.
No model-proposed business operation is executed and no old run is resumed.
"""
import base64,fcntl,hashlib,json,os,sqlite3,sys,time,uuid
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

OUT=ROOT/'artifacts/industrial/full_task_budget_v2_20261110'
LOCK=Path('/opt/industrial-runtime/full_task_budget_v2_20261110.lock')
MAX_INPUT=64000;MAX_OUTPUT=2048;MAX_CALLS=40;ENVELOPE=120000
ROLES=['monitoring','knowledge','workorder']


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
 persist(journal,{'event':'owned','reservation_id':identity,'batch':cfg['batch_id'],'task_scope':scope,'call_envelope':MAX_CALLS,'token_envelope':ENVELOPE,'time':time.time(),'purpose':'one_full_dev_task_budget'})
 with sqlite3.connect(ledger,timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');changed=db.execute("update task_envelopes set status='active' where batch=? and scope=? and status='preparing'",(cfg['batch_id'],scope)).rowcount
  if changed!=1:raise SpendingBlocked('envelope activation mismatch')


def release(cfg,scope):
 identity='task_'+hashlib.sha256((cfg['batch_id']+scope).encode()).hexdigest()
 persist(Path(cfg['receipt_directory']),{'event':'released','reservation_id':identity,'batch':cfg['batch_id'],'task_scope':scope,'time':time.time()})
 with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
  db.execute('PRAGMA synchronous=FULL');changed=db.execute("update task_envelopes set status='released' where batch=? and scope=? and status='active'",(cfg['batch_id'],scope)).rowcount
  if changed!=1:raise SpendingBlocked('envelope release mismatch')


class ScopedProvider:
 backend='api'
 def __init__(self,role,trace,cfg,scope,plan_sha,artifact):
  self.role=role;self.trace=trace;self.trace.touch(exist_ok=True);self.cfg=cfg;self.scope=scope;self.plan_sha=plan_sha;self.artifact=artifact;self.model=MODELS['experts'];self.max_tokens=MAX_OUTPUT;self.calls=0;self.last_usage=None;self.last_request_sent=False
 def event(self,x):
  with self.trace.open('a') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n');f.flush()
 def chat(self,messages,**options):
  self.last_request_sent=False;self.last_usage=None;purpose=options.pop('_purpose',None);scope=options.pop('_task_scope',None)
  if purpose!='expert_'+self.role or scope!=self.scope or self.calls>=MAX_CALLS:raise SpendingBlocked('role, task scope, or task call limit mismatch')
  if self.cfg['paid_api_enabled'] is not False:raise SpendingBlocked('ordinary paid must remain paused')
  body={'model':self.model,'messages':messages,'max_tokens':MAX_OUTPUT,'stream':False,'temperature':0,**API['generation'],**options}
  if body.get('thinking')!={'type':'enabled'} or body.get('reasoning_effort')!='max' or body.get('tool_choice')!='auto' or body.get('max_tokens')!=MAX_OUTPUT:raise SpendingBlocked('generation contract mismatch')
  size=input_bytes(messages,{k:v for k,v in body.items() if k!='messages'})
  if size>MAX_INPUT:raise SpendingBlocked('input exceeds fixed 64000-byte bound')
  key=credential(self.model);case_id=self.role+'_'+str(self.calls+1);self.calls+=1
  reservation=_reserve_controlled(self.cfg,self.model,size,MAX_OUTPUT,messages,body,purpose='scoped_full_task_budget',request_scope='full_task_budget:'+self.plan_sha,task_scope=self.scope,probe={'plan_sha256':self.plan_sha,'case_id':case_id,'max_calls':MAX_CALLS,'reservation_limit':ENVELOPE})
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
   if data.get('model')!=self.model or self.last_usage is None or self.last_usage['completion_tokens']>MAX_OUTPUT:raise ValueError('model identity or usage contract failed')
   if data['choices'][0].get('finish_reason')=='length':raise ValueError('expert output truncated at fixed limit')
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



def main():
 import subprocess
 from industrial_agent.environment.run import RunEnvironment
 from industrial_agent.runtime import Runtime
 from industrial_agent.rag.client import RagClient
 from industrial_agent.backends import LocalHTTPBackend
 from industrial_agent.synthetic_user_policy import should_auto_approve
 from industrial_agent.config import load_budget
 plan=read(OUT/'plan.json');auth=read(OUT/'authorization.json');plan_sha=sha(plan)
 if (auth.get('approved') is not True or auth.get('plan_sha256')!=plan_sha or auth.get('runner_sha256')!=file_sha(__file__) or auth.get('max_calls')!=MAX_CALLS or auth.get('reservation_limit')!=ENVELOPE or auth.get('expires_unix',0)<=time.time()):raise SpendingBlocked('exact bounded task authorization missing')
 from checkpoint_episode import save_episode_checkpoint
 if os.environ.get('CUDA_VISIBLE_DEVICES')!='1':raise SpendingBlocked('retrieval must use physical GPU 1 as logical cuda:0')
 cfg,control_sha=control_snapshot();budget,source=load_budget()
 if cfg['paid_api_enabled'] is not False or cfg['max_inflight']!=1 or control_sha!=plan['control_sha256'] or source['sha256']!=plan['budget_sha256']:raise SpendingBlocked('control or budget changed')
 if (budget['limits']['api_calls'],budget['limits']['input_plus_output_tokens'],budget['limits']['coordinator_steps'])!=(40,120000,24):raise SpendingBlocked('task limits changed')
 validate_quota(cfg)
 for name,h in plan['source_sha256'].items():
  if file_sha(ROOT/name)!=h:raise SpendingBlocked('source changed: '+name)
 if (OUT/'run_started.json').exists():raise SpendingBlocked('previous run exists; reconcile and never restart')
 case=plan['case'];run_id=case['run_id'];env=RunEnvironment(run_id)
 if env.root.exists():raise SpendingBlocked('run namespace exists; never reset')
 health=httpx.get('http://127.0.0.1:18083/health',timeout=5,trust_env=False);health.raise_for_status();health=health.json()
 if health.get('ready') is not True or health.get('model')!='Qwen3-1.7B:base' or health.get('context')!=49152:raise SpendingBlocked('local base coordinator identity/context mismatch')
 if health.get('policy_version')!=plan['base_policy_version']:raise SpendingBlocked('local policy hash mismatch')
 LOCK.parent.mkdir(parents=True,exist_ok=True)
 with LOCK.open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError as e:raise SpendingBlocked('another task owns lock') from e
  scope='full_task_budget:'+plan_sha;admit(cfg,scope);save_new(OUT/'run_started.json',{'plan_sha256':plan_sha,'scope':scope,'time':time.time(),'max_calls':MAX_CALLS,'reserved_units':ENVELOPE,'server_health':health})
  rag=None;runtime=None;error=None;state=None;checkpoint=None
  try:
   rag=RagClient(device='cuda:0',log_path='/opt/industrial-training/full_task_budget_rag_v2_20261110.log')
   store,sim=env.initialize(case['scenario']);store.close();sim.close();artifact=OUT/run_id;artifact.mkdir(exist_ok=False)
   providers={r:ScopedProvider(r,env.root/(r+'.api.jsonl'),cfg,scope,plan_sha,artifact) for r in ROLES}
   class LocalStopBackend(LocalHTTPBackend):
    def event(self,**data):
     super().event(**data)
     if data.get('kind')=='local_raw_response' and data['data']['choices'][0].get('finish_reason')=='length':raise ValueError('local coordinator output truncated at fixed limit')
   providers['coordinator']=LocalStopBackend('Qwen3-1.7B:base','http://127.0.0.1:18083/v1',env.root/'coordinator.local.jsonl')
   class StopOnFirstErrorRuntime(Runtime):
    def event(self,kind,**data):
     super().event(kind,**data)
     if kind in {'tool_rejected','expert_result_rejected','action_rejected'}:raise SpendingBlocked('bounded task stops at first rejected action or tool')
    def execute_tool(self,*args,**kwargs):
     try:return super().execute_tool(*args,**kwargs)
     except Exception as e:raise SpendingBlocked('bounded task stops on first tool error') from e
   runtime=StopOnFirstErrorRuntime(run_id,rag=rag,providers=providers)
   pub=case['public'];runtime.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
   runtime.meter.task_scope=scope;runtime.meter.remote_envelope_checked=True;runtime.meter.envelope_control=cfg
   state=runtime.run()
   while should_auto_approve(case['private'],state):
    q=state['pending_question'];runtime.event('synthetic_user_approval',proposal_hash=q['proposal_hash'],synthetic=True);runtime.approve_pending('批准当前明确方案 '+q['proposal_hash']);state=runtime.run()
   state=runtime.state()
  except Exception as e:
   error={'kind':type(e).__name__,'message':str(e)[:500]}
   if runtime is not None:
    state=runtime.state()
    if state['lifecycle']=='RUNNING':
     runtime.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,lifecycle='FAILED_BLOCKED',outcome={'reason':'bounded task first error','error':error});state=runtime.state()
  finally:
   if runtime is not None:runtime.close()
   if rag:rag.close()
  if state is not None:
   checkpoint=save_episode_checkpoint(run_id,OUT/run_id/'checkpoint')
  with sqlite3.connect(cfg['ledger_path']) as db:
   owner=db.execute('select scope,status from task_envelopes where batch=?',(cfg['batch_id'],)).fetchone()
  if error is None and state is not None and state['lifecycle'] not in {'COMPLETED','CANCELLED','BUDGET_EXHAUSTED','FAILED_BLOCKED'}:
   # A deliberate WAITING_USER/WAITING_EXTERNAL may require future continuation;
   # retain the envelope rather than silently releasing it.
   pass
  save_new(OUT/'terminal.json',{'plan_sha256':plan_sha,'run_id':run_id,'error':error,'lifecycle':state.get('lifecycle') if state else None,'budget':state.get('budget') if state else None,'outcome':state.get('outcome') if state else None,'envelope':list(owner) if owner else None,'checkpoint_available':checkpoint is not None,'stop_on_first_error':True,'formal_budget_accepted':False})
  print(json.dumps({'error':error,'lifecycle':state.get('lifecycle') if state else None,'budget':state.get('budget') if state else None,'envelope':owner},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
