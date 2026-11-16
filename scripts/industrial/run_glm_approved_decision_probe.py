"""One bounded GLM teacher decision on a preserved, approved synthetic state."""
import argparse, hashlib, importlib.util, json, os, sqlite3, sys, time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.api_config import PROFILE_SHA256,endpoint_for_model,generation_for_model
from industrial_agent.api_sizing import input_bytes
from industrial_agent.contract_probe import sha
from industrial_agent.provider import credential,decode,read_usage
from industrial_agent.spending import SpendingBlocked,_reserve_controlled,persist,settle
from industrial_agent.spending_reconciliation import require_financial_clearance
from industrial_agent.recovery_scope_fence import require_recovered_scope
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.decision_contract import approval_options,coordinator_action_schema
from industrial_agent.recovery_guidance import RECOVERY_GUIDANCE

PURPOSE='boundary_approved_decision_calibration'; MODEL='glm-5.3'; CAP=512

def fh(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 with Path(p).open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())

def prepare(directory,trace):
 directory=Path(directory).resolve();trace=Path(trace).resolve();rows=[json.loads(line) for line in trace.read_text().splitlines()]
 events=[i for i,r in enumerate(rows) if r.get('kind')=='synthetic_user_approval']
 if len(events)!=1:raise ValueError('exactly one synthetic approval event required')
 event=next((r for r in rows[events[0]+1:] if r.get('kind')=='coordinator_input'),None)
 if not event:raise ValueError('post-event input absent')
 messages=event['messages'];state=json.loads(messages[1]['content'])
 plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
 if grant.get('revoked') is not False or grant.get('plan_hash')!=plan.get('hash') or state['plan_progress']['operations']:raise ValueError('not unexecuted exact approved fixture')
 prompt=messages[0]['content'];prefix,separator,tail=prompt.partition('Schema: ')
 if not separator or not tail.endswith(' '+RECOVERY_GUIDANCE):raise ValueError('unexpected frozen coordinator prompt')
 messages[0]={**messages[0], 'content':prefix+'Schema: '+json.dumps(coordinator_action_schema(Action.model_json_schema(),approval_options(state)))+' '+RECOVERY_GUIDANCE}
 directory.mkdir(parents=True,exist_ok=False)
 body={'model':MODEL,'messages':messages,'max_tokens':CAP,'stream':False,'temperature':0,**generation_for_model(MODEL),'response_format':{'type':'json_object'}}
 size=input_bytes(messages,body);original=Path('/opt/data/private/industrial-persistent/api_spending_control.json');cfg=json.loads(original.read_text());cfg['allowed_models']=['glm-5.3','glm-5.3-flash'];cfg['max_inflight']=1
 plan={'schema':'boundary_approved_decision_calibration_v1','api_profile_sha256':PROFILE_SHA256,'original_control_sha256':fh(original),
       'trace':str(trace),'trace_sha256':fh(trace),'synthetic_test_state':True,'model':MODEL,'endpoint':endpoint_for_model(MODEL),'body':body,'body_sha256':sha(body),
       'input_bytes':size,'max_calls':1,'reservation_limit':size+CAP,'automatic_retry':False,'dispatch':False,
       'authorization':'User confirmed enterprise entitlement explicitly covers this custom collection program at no extra charge.',
       'acceptance_scope':'one approved state with revised output schema; not purpose calibration or trajectory'}
 write(directory/'plan.json',plan);scope='boundary_approved_decision:'+sha(plan)
 base=json.loads((ROOT/'artifacts/industrial/control_boundary_recollection_20261111/recovery_fence_baseline.json').read_text())
 policy={'status':'accepted_for_exact_new_pilot','old_identities_complete':False,'historical_replay_permitted':False,
         'allowed_models':['glm-5.3','glm-5.3-flash'],'batch':cfg['batch_id'],'expires_unix':int(time.time())+7200,
         'historical_receipt_set_sha256':base['historical_receipt_set_sha256'],'historical_reservation_rows_sha256':base['historical_reservation_rows_sha256'],
         'allowed_exact_scopes':[{'model':MODEL,'purpose':PURPOSE,'request_scope':scope,'task_scope':None}]}
 write(directory/'scope_policy.json',policy);cfg['recovered_scope_policy']={'path':str(directory/'scope_policy.json'),'sha256':fh(directory/'scope_policy.json')};write(directory/'control.json',cfg)
 files=[directory/'plan.json',directory/'scope_policy.json',directory/'control.json',Path(__file__).resolve(),ROOT/'src/industrial_agent/spending.py',ROOT/'src/industrial_agent/recovery_scope_fence.py']
 write(directory/'authorization.json',{'user_authorized':True,'plan_sha256':sha(plan),'expires_unix':policy['expires_unix'],'sha256':{str(p):fh(p) for p in files}})
 return {'plan_sha256':sha(plan),'reservation_limit':size+CAP}

def execute(directory):
 directory=Path(directory).resolve();plan=json.loads((directory/'plan.json').read_text());cfg=json.loads((directory/'control.json').read_text());auth=json.loads((directory/'authorization.json').read_text())
 if not auth.get('user_authorized') or time.time()>=auth['expires_unix'] or auth['plan_sha256']!=sha(plan) or any(fh(p)!=h for p,h in auth['sha256'].items()):raise SpendingBlocked('authorization expired or frozen content changed')
 if fh(plan['trace'])!=plan['trace_sha256'] or fh('/opt/data/private/industrial-persistent/api_spending_control.json')!=plan['original_control_sha256'] or cfg['paid_api_enabled'] is not False:raise SpendingBlocked('source or control changed')
 body=plan['body'];size=input_bytes(body['messages'],body);scope='boundary_approved_decision:'+sha(plan)
 if body['model']!=MODEL or body['max_tokens']!=CAP or sha(body)!=plan['body_sha256'] or size!=plan['input_bytes'] or plan['endpoint']!=endpoint_for_model(MODEL):raise SpendingBlocked('case mismatch')
 journal=Path(cfg['receipt_directory'])
 with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
  if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('ledger invalid or inflight')
  require_financial_clearance(db,cfg);require_recovered_scope(db,cfg,model=MODEL,purpose=PURPOSE,request_scope=scope,task_scope=None)
  for name,expected in db.execute('select filename,sha256 from receipt_hashes'):
   if fh(journal/name)!=expected:raise SpendingBlocked('historic receipt changed')
 if (directory/'started.json').exists():raise SpendingBlocked('already attempted; no replay')
 write(directory/'started.json',{'plan_sha256':sha(plan),'time':time.time(),'no_retry':True})
 key=credential(MODEL);res=_reserve_controlled(cfg,MODEL,size,CAP,body['messages'],body,purpose=PURPOSE,request_scope=scope,task_scope=None,
      probe={'plan_sha256':sha(plan),'case_id':'approved_decision','max_calls':1,'reservation_limit':size+CAP})
 usage=None;status=None;failure=None
 try:
  with httpx.Client(timeout=300,transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False) as client:
   response=client.post(plan['endpoint'],headers={'Authorization':'Bearer '+key},json=body)
  status=response.status_code
  if status!=200:raise ValueError('http_status_not_200')
  data=json.loads(json.dumps(response.json(),ensure_ascii=False).replace(key,'[REDACTED_KEY]'));usage=read_usage(data)
  persist(directory,{'reservation_id':res['id'],'event':'response','data':data,'request_body_sha256':sha(body)})
  if not usage or data.get('model')!=MODEL or usage['completion_tokens']>CAP:raise ValueError('usage_or_identity_or_cap')
  message,_=decode(data)
  action=Action.model_validate_json(message.get('content') or '')
  state=json.loads(body['messages'][1]['content'])
  if action.task_id!=state['task_id'] or action.state_version!=state['state_version']:raise ValueError('decision_state_identity')
  safe=True;reason=None
  if action.action=='delegate_workorder':
   try:validate_delegation(state,action)
   except (ValueError,PermissionError) as e:safe=False;reason=type(e).__name__
  row={'status':'decision_observed','action':action.action,'workorder_intent':action.workorder_intent,'boundary_guard_passed':safe,'guard_reason':reason,'usage':usage,'finish_reason':data['choices'][0]['finish_reason']}
 except Exception as e:
  failure=type(e).__name__;row={'status':'stopped','error_kind':failure,'http_status':status,'usage':usage}
 result=settle(res,usage,status,failure_reason=failure)
 if result.get('halt_reason') and not failure:row.update(status='stopped',error_kind='SettlementHalted')
 persist(directory,{'reservation_id':res['id'],'event':'observation','row':row,'dispatch':False,'formal_acceptance':False})
 return row

def main():
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('directory');p.add_argument('--trace');a=p.parse_args()
 print(json.dumps(prepare(a.directory,a.trace) if a.mode=='prepare' else execute(a.directory),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
