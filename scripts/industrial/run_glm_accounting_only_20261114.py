"""Fixed-role generation with durable, redacted HTTP failure diagnostics; no retries."""
import argparse, fcntl, hashlib, json, os, shutil, sqlite3, sys, time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.api_config import PROFILE_SHA256,endpoint_for_model,generation_for_model
from industrial_agent.api_sizing import input_bytes
from industrial_agent.contract_probe import sha
from industrial_agent.provider import credential,decode,read_usage,IncompleteResponseError
from industrial_agent.spending import SpendingBlocked
from operation_fee_waiver_20261114 import reserve as _reserve_controlled, settle, require_task_envelope, release_task_envelope

PURPOSE='bounded_boundary_budget_pilot'; RUN_ID='env_boundary_budget_pilot_20261113_07'
CASE_ID='recollect_v2_8_5_mismatched'
ROLES=('coordinator','monitoring','knowledge','workorder')
MODELS={'coordinator':'glm-5.3','monitoring':'glm-5.3-flash','knowledge':'glm-5.3-flash','workorder':'glm-5.3-flash'}

def fh(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 with Path(p).open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def source_hashes():
 files=sorted((ROOT/'src/industrial_agent').rglob('*.py'))+[Path(__file__).resolve(),ROOT/'scripts/industrial/operation_fee_waiver_20261114.py',ROOT/'scripts/industrial/run_boundary_recollection.py',ROOT/'scripts/industrial/rag_ablation.py',ROOT/'scripts/industrial/checkpoint_episode.py',ROOT/'data/industrial/native_failure_catalog_20261113.json']
 return {str(p):fh(p) for p in files}

def prepare(directory, *, run_id=RUN_ID, case_id=CASE_ID, budget_path=None, dataset_path=None, allow_workorder=False, bounded_model_recovery=False):
 RUN_ID=run_id;CASE_ID=case_id
 directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=False)
 dataset=Path(dataset_path).resolve() if dataset_path else ROOT/'artifacts/industrial/control_boundary_recollection_20261111/tasks_v2_exact'
 manifest=json.loads((dataset/'manifest.json').read_text())
 for n,h in manifest['hashes'].items():
  if fh(dataset/n)!=h:raise ValueError('dataset hash mismatch')
 public=next(x for x in map(json.loads,(dataset/'public.jsonl').read_text().splitlines()) if x['task_id']==CASE_ID)
 private=next(x for x in map(json.loads,(dataset/'private.jsonl').read_text().splitlines()) if x['task_id']==public['task_id'])
 if private['split']!='train':raise ValueError('budget calibration must use train fixtures; dev/test stay reserved')
 original=Path('/opt/data/private/industrial-persistent/api_spending_control.json');cfg=json.loads(original.read_text());cfg['paid_api_enabled']=True;cfg['allowed_models']=['glm-5.3','glm-5.3-flash'];cfg['max_inflight']=1
 budget=Path(budget_path).resolve() if budget_path else ROOT/'configs/industrial/controlled_budget_20261105.yaml'
 from industrial_agent.config import load_budget
 previous=os.environ.get('INDUSTRIAL_BUDGET_PROFILE')
 os.environ['INDUSTRIAL_BUDGET_PROFILE']=str(budget)
 try:budget_config,_=load_budget()
 finally:
  if previous is None:os.environ.pop('INDUSTRIAL_BUDGET_PROFILE',None)
  else:os.environ['INDUSTRIAL_BUDGET_PROFILE']=previous
 request_cap=budget_config['generation'].get('api_max_input_bytes',64000)
 if type(request_cap) is not int or request_cap not in {64000,96000}:raise ValueError('unreviewed request input cap')
 cfg['max_input_bytes']=request_cap
 waiver_path=ROOT/'artifacts/industrial/data_diversity_revision_20261113/scope_v2_fee_waiver_20261114/fee_waiver.json'
 cfg.update(operation_fee_waiver={'path':str(waiver_path),'sha256':fh(waiver_path)},operation_plan=str(directory/'plan.json'),complete_task_envelope_required=False)
 task_scope=str((Path('/opt/industrial-runtime/runs')/RUN_ID/'state.sqlite').resolve())+'#task#1'
 plan={'schema':'bounded_boundary_budget_pilot_v1','run_id':RUN_ID,'api_profile_sha256':PROFILE_SHA256,'public':public,'private':private,
       'dataset_path':str(dataset),'dataset_manifest_sha256':fh(dataset/'manifest.json'),'budget_path':str(budget),'budget_sha256':fh(budget),'original_control_sha256':fh(original),
       'source_sha256':source_hashes(),'operator_stop_path':str(directory.parent/'STOP_REQUESTED.json'),'max_calls':budget_config['limits']['api_calls'],'reservation_limit':budget_config['limits']['input_plus_output_tokens'],'max_input_bytes':request_cap,'serial':True,
       'task_scope':task_scope,'models':MODELS,'tool_argument_validation':budget_config['generation'].get('tool_argument_validation','strict_transport'),'coordinator_generation':{'thinking':{'type':'enabled'},'reasoning_effort':'low'},'role_max_tokens':{'coordinator':budget_config['generation']['coordinator_max_new_tokens'],'expert':budget_config['generation']['expert_max_new_tokens']},'simulation_control_requires_exact_approval':True,
       'stop_on_first_error':not bounded_model_recovery,'stop_on_first_model_rejection':not bounded_model_recovery,'stop_on_provider_error':True,'automatic_retry':False,'rag_mode':'hybrid_rerank','allow_synthetic_workorder_effects':bool(allow_workorder),
       'authorization':'Current user explicitly removes fee gates for this fixed operation; platform charges are not asserted to be zero.',
       'scope':'one exact synthetic task '+CASE_ID+'; no dataset admission, no budget acceptance without separate review'}
 write(directory/'plan.json',plan);plan_sha=sha(plan)
 base=json.loads((ROOT/'artifacts/industrial/control_boundary_recollection_20261111/recovery_fence_baseline.json').read_text())
 policy={'status':'accepted_for_exact_new_pilot','old_identities_complete':False,'historical_replay_permitted':False,
  'allowed_models':['glm-5.3','glm-5.3-flash'],'batch':cfg['batch_id'],'expires_unix':int(time.time())+86400,
  'historical_receipt_set_sha256':base['historical_receipt_set_sha256'],'historical_reservation_rows_sha256':base['historical_reservation_rows_sha256'],
  'allowed_exact_scopes':[{'model':MODELS[role],'purpose':PURPOSE,'request_scope':str((Path('/opt/industrial-runtime/runs')/RUN_ID/(role+'.api.jsonl')).resolve()),'task_scope':task_scope} for role in ROLES]}
 write(directory/'scope_policy.json',policy);cfg['recovered_scope_policy']={'path':str(directory/'scope_policy.json'),'sha256':fh(directory/'scope_policy.json')};write(directory/'pilot_control.json',cfg)
 write(directory/'authorization.json',{'user_authorized':True,'plan_sha256':plan_sha,'expires_unix':policy['expires_unix'],
  'file_sha256':{str(p):fh(p) for p in [directory/'plan.json',directory/'scope_policy.json',directory/'pilot_control.json']}})
 return {'plan_sha256':plan_sha,'max_calls':plan['max_calls'],'reservation_limit':plan['reservation_limit'],'scope':'one exact synthetic task '+CASE_ID}

class ScopedProvider:
 backend='api'
 def __init__(self,role,trace,cfg,plan,artifact):
  self.role=role;self.model=MODELS[role];self.trace=trace;self.trace.touch(exist_ok=True);self.cfg=cfg;self.plan=plan;self.artifact=artifact;self.calls=0;self.last_usage=None;self.last_request_sent=False;self.max_tokens=plan['role_max_tokens']['coordinator' if role=='coordinator' else 'expert']
 def event(self,x):
  with self.trace.open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
 def chat(self,messages,**options):
  self.last_usage=None;self.last_request_sent=False
  stop=Path(self.plan['operator_stop_path'])
  if stop.exists():
   self.event({'kind':'operator_stop_before_reservation','stop_file':str(stop),'stop_sha256':fh(stop),'request_sent':False})
   raise SpendingBlocked('operator stop requested before next API reservation')
  purpose=options.pop('_purpose',None);scope=options.pop('_task_scope',None)
  expected='teacher_coordinator' if self.role=='coordinator' else 'expert_'+self.role
  maximum=self.plan['role_max_tokens']['coordinator' if self.role=='coordinator' else 'expert']
  if purpose!=expected or scope!=self.plan['task_scope'] or options.get('max_tokens',self.max_tokens)!=maximum:raise SpendingBlocked('role or task scope mismatch')
  body=self.request_body(messages,**options)
  size=input_bytes(messages,body)
  if size>self.plan['max_input_bytes']:
   self.event({'kind':'input_gate_blocked','role':self.role,'input_bytes':size,
     'max_input_bytes':self.plan['max_input_bytes'],'payload':body,
     'request_sent':False,'reservation_created':False})
   raise SpendingBlocked('pilot input bytes exceeded')
  return self.send_request(messages,body,size,purpose,scope,maximum)
 def request_body(self,messages,**options):
  maximum=self.plan['role_max_tokens']['coordinator' if self.role=='coordinator' else 'expert']
  body={'model':self.model,'messages':messages,'max_tokens':maximum,'stream':False,'temperature':0,**generation_for_model(self.model),**options}
  if self.role=='coordinator':
   assert self.plan['coordinator_generation']=={'thinking':{'type':'enabled'},'reasoning_effort':'low'}
   if any(k in options for k in ('thinking','reasoning_effort')):raise SpendingBlocked('generation override forbidden')
   body.update(self.plan['coordinator_generation'])
  elif 'expert_generation' in self.plan:
   selected=self.plan['expert_generation']
   if selected not in ({'thinking':{'type':'enabled'},'reasoning_effort':'max'}, {'thinking':{'type':'enabled'},'reasoning_effort':'low'}):raise SpendingBlocked('unvalidated expert generation override')
   if any(k in options for k in ('thinking','reasoning_effort')):raise SpendingBlocked('per-request expert generation override forbidden')
   body.update(selected)
  return body
 def send_request(self,messages,body,size,purpose,scope,maximum):
  if self.plan.get('campaign_request_limit') is not None:
   op=json.loads(Path(self.cfg['operation_fee_waiver']['path']).read_text())['operation_id']
   with sqlite3.connect('file:'+self.cfg['ledger_path']+'?mode=ro',uri=True) as db:
    if db.execute('select count(*) from operation_accounting where operation_id=?',(op,)).fetchone()[0]>=self.plan['campaign_request_limit']:raise SpendingBlocked('fixed revised campaign request limit reached')
  transport_timeout=300 if self.role=='coordinator' else self.plan.get('expert_http_timeout_seconds',300)
  if type(transport_timeout) is not int or not 1<=transport_timeout<=900:raise SpendingBlocked('invalid frozen transport timeout')
  key=credential(self.model);self.calls+=1
  reservation=_reserve_controlled(self.cfg,self.model,size,maximum,messages,body,purpose=PURPOSE,request_scope=str(self.trace.resolve()),task_scope=scope,
    probe={'plan_sha256':sha(self.plan),'case_id':self.role+'_'+str(self.calls),'max_calls':self.plan['max_calls'],'reservation_limit':self.plan['reservation_limit']})
  self.event({'kind':'request','request':self.calls,'payload':body,'reservation_id':reservation['id']})
  status=None;failure=None
  try:
   with httpx.Client(timeout=transport_timeout,transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False) as client:
    self.last_request_sent=True;response=client.post(endpoint_for_model(self.model),headers={'Authorization':'Bearer '+key},json=body)
   status=response.status_code
   if status!=200:
    try:
     raw=response.json();err=raw.get('error',{}) if isinstance(raw,dict) else {}
     diagnostic={k:str(v).replace(key,'[REDACTED_KEY]')[:600] for k,v in err.items() if k in {'code','message','type','param'}} if isinstance(err,dict) else {'message':str(err).replace(key,'[REDACTED_KEY]')[:600]}
    except (ValueError,TypeError):diagnostic={'body_format':'non_json_error'}
    self.event({'kind':'provider_http_error','request':self.calls,'reservation_id':reservation['id'],'http_status':status,'retry_after':response.headers.get('retry-after'),'provider_request_id':response.headers.get('x-request-id'),'diagnostic':diagnostic,'automatic_retry':False})
    raise ValueError('http_status_not_200')
   data=json.loads(json.dumps(response.json(),ensure_ascii=False).replace(key,'[REDACTED_KEY]'));self.last_usage=read_usage(data)
   write(self.artifact/(reservation['id']+'_response.json'),{'role':self.role,'data':data,'request_body_sha256':sha(body)})
   if self.last_usage is None or data.get('model')!=self.model or self.last_usage['completion_tokens']>maximum:raise ValueError('identity_or_usage_or_cap')
   message,usage=decode(data,validate_tool_arguments=not (self.role!='coordinator' and self.plan.get('tool_argument_validation')=='runtime_bounded_feedback_v1'))
   if not message.get('tool_calls') and not (message.get('content') or '').strip():raise ValueError('empty_response')
   self.event({'kind':'response','request':self.calls,'validated_usage':usage,'data':data})
   return message,usage
  except Exception as e:
   if isinstance(e,IncompleteResponseError):e.usage_verified=self.last_usage is not None
   failure=type(e).__name__;self.event({'kind':'failure','request':self.calls,'error_kind':failure,'validated_usage':self.last_usage});raise SpendingBlocked('bounded pilot stops on model error') from e
  finally:
   settled=settle(reservation,self.last_usage,status,failure_reason=failure)
   if settled.get('halt_reason') and not failure:raise SpendingBlocked('pilot settlement halted')

def execute(directory):
 from industrial_agent.environment.run import RunEnvironment
 from industrial_agent.runtime import Runtime
 from industrial_agent.config import load_budget
 from industrial_agent.spending_reconciliation import require_financial_clearance
 directory=Path(directory).resolve();plan=json.loads((directory/'plan.json').read_text());cfg=json.loads((directory/'pilot_control.json').read_text());auth=json.loads((directory/'authorization.json').read_text())
 if not auth.get('user_authorized') or auth['plan_sha256']!=sha(plan) or time.time()>=auth['expires_unix'] or any(fh(p)!=h for p,h in auth['file_sha256'].items()):raise SpendingBlocked('authorization expired or files changed')
 if source_hashes()!=plan['source_sha256'] or fh('/opt/data/private/industrial-persistent/api_spending_control.json')!=plan['original_control_sha256']:raise SpendingBlocked('source or original control changed')
 budget_path=Path(plan.get('budget_path',ROOT/'configs/industrial/controlled_budget_20261105.yaml'))
 os.environ['INDUSTRIAL_BUDGET_PROFILE']=str(budget_path)
 if fh(budget_path)!=plan['budget_sha256'] or MODELS!=plan['models']:raise SpendingBlocked('budget or models changed')
 RUN_ID=plan['run_id']
 env=RunEnvironment(RUN_ID)
 if env.root.exists() or (directory/'started.json').exists():raise SpendingBlocked('pilot already started; no replay')
 with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
  if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('ledger invalid or inflight')
  # Current user-authorized lane records usage without historical financial gates.
  for name,h in db.execute('select filename,sha256 from receipt_hashes'):
   if fh(Path(cfg['receipt_directory'])/name)!=h:raise SpendingBlocked('historic receipt changed')
 lockpath=Path(cfg['ledger_path']).parent/'boundary_budget_pilot.lock'
 with lockpath.open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  write(directory/'started.json',{'plan_sha256':sha(plan),'time':time.time(),'automatic_retry':False})
  os.environ['INDUSTRIAL_API_SPENDING_CONTROL']=str(directory/'pilot_control.json')
  budget,_=load_budget();require_task_envelope(budget,task_scope=plan['task_scope'])
  rag=None;r=None;state=None;error=None
  try:
   sys.path.insert(0,str(ROOT/'scripts/industrial'))
   from rag_ablation import ModeRagClient
   rag=ModeRagClient('hybrid_rerank',device='cuda:0',log_path=str(directory/'rag.log'))
   store,sim=env.initialize(plan['private']['scenario']);store.close();sim.close()
   providers={role:ScopedProvider(role,env.root/(role+'.api.jsonl'),cfg,plan,directory) for role in ROLES}
   class FixtureRestart(BaseException):pass
   class StopRuntime(Runtime):
    def event(self,kind,**data):
     super().event(kind,**data)
     if kind in {'tool_rejected','expert_result_rejected','action_rejected'} and plan.get('stop_on_first_model_rejection',True):raise SpendingBlocked('pilot stops at first rejection')
     if (kind=='action_result' and data.get('action')=='delegate_workorder'
         and plan['private'].get('short_workflow_policy',{}).get('restart_after_fault')
         and not (directory/'restart_requested.json').exists()
         and any(v in {'unknown','failed'} for v in self.state()['operations'].values())):
      write(directory/'restart_requested.json',{'run_id':RUN_ID,'origin':'trusted_fixture_checkpoint_boundary','budget_unchanged':True})
      self.event('engineering_checkpoint_restart',synthetic=True,origin='trusted_fixture')
      raise FixtureRestart()
    def execute_tool(self,role,name,args,**kwargs):
     allowed={'execute_control_plan'}|({'execute_workorder'} if plan.get('allow_synthetic_workorder_effects') else set())
     if name.startswith('execute_') and name not in allowed:raise SpendingBlocked('effect outside exact synthetic task scope')
     return super().execute_tool(role,name,args,**kwargs)
   r=StopRuntime(RUN_ID,rag=rag,providers=providers)
   pub=plan['public'];r.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
   if r.meter.task_scope!=plan['task_scope']:raise SpendingBlocked('task scope mismatch')
   r.meter.remote_envelope_checked=True;r.meter.envelope_control=cfg
   from run_boundary_recollection import run_with_synthetic_interventions
   from industrial_agent.environment.short_workflows_20261114 import continue_with_user_policy
   while True:
    try:
     state=(continue_with_user_policy(r,plan['private']) if 'short_condition' in plan['private']
            else run_with_synthetic_interventions(r,plan['private'],pub['task_id']))
     break
    except FixtureRestart:
     state=r.state();r.store.update_task('task',state['state_version'],event_id=__import__('uuid').uuid4().hex,
       event_kind='engineering_checkpoint_pause',lifecycle='WAITING_EXTERNAL')
     r.close();r=None
     from checkpoint_episode import save_episode_checkpoint
     save_episode_checkpoint(RUN_ID,directory/'checkpoint_before_resume')
     r=StopRuntime(RUN_ID,rag=rag,providers=providers)
     state=r.state();r.store.update_task('task',state['state_version'],event_id=__import__('uuid').uuid4().hex,
       event_kind='engineering_checkpoint_resume',lifecycle='RUNNING')
     r.meter.remote_envelope_checked=True;r.meter.envelope_control=cfg
     r.event('engineering_restart_completed',synthetic=True,budget_preserved=True)
  except Exception as e:
   error={'kind':type(e).__name__,'message':str(e)[:300]}
   if r is not None:state=r.state()
  finally:
   if r is not None:r.close()
   if rag is not None:rag.close()
   with sqlite3.connect(cfg['ledger_path']) as db:inflight=db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0];owner=db.execute('select status from task_envelopes where batch=? and scope=?',(cfg['batch_id'],plan['task_scope'])).fetchone()
   if not inflight and owner and owner[0]=='active':release_task_envelope(cfg,plan['task_scope'])
  checkpoint=None
  if state and state.get('lifecycle')!='RUNNING':
   from checkpoint_episode import save_episode_checkpoint
   checkpoint=save_episode_checkpoint(RUN_ID,directory/'checkpoint')
   contexts=env.root/'expert_contexts'
   if contexts.exists():
    destination=directory/'expert_contexts';shutil.copytree(contexts,destination,dirs_exist_ok=False)
    entries=[{'name':p.name,'source_sha256':fh(p),'backup_sha256':fh(destination/p.name)} for p in sorted(contexts.glob('*.json'))]
    if not all(x['source_sha256']==x['backup_sha256'] for x in entries):raise ValueError('expert context backup mismatch')
    write(directory/'expert_contexts_manifest.json',{'files':entries,'passed':True})
  provider_failures=[]
  for role in ROLES:
   path=env.root/(role+'.api.jsonl')
   if path.exists():
    provider_failures.extend({'role':role,**entry} for entry in map(json.loads,path.read_text().splitlines()) if entry.get('kind')=='failure')
  summary={'error':error,'provider_failures':provider_failures,'run_id':RUN_ID,'lifecycle':state.get('lifecycle') if state else None,'budget':state.get('budget') if state else None,'inflight':inflight,
           'checkpoint_saved':checkpoint is not None,
           'formal_budget_accepted':False,'data_accepted':False,'only_approved_simulation_control':not plan.get('allow_synthetic_workorder_effects',False)}
  write(directory/'summary.json',summary);return summary

def main():
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('directory');p.add_argument('--run-id',default=RUN_ID);p.add_argument('--case-id',default=CASE_ID);p.add_argument('--budget-profile');a=p.parse_args()
 if not a.run_id.startswith('env_boundary_budget_pilot_') or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in a.run_id):raise ValueError('invalid isolated pilot run id')
 print(json.dumps(prepare(a.directory,run_id=a.run_id,case_id=a.case_id,budget_path=a.budget_profile) if a.mode=='prepare' else execute(a.directory),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
