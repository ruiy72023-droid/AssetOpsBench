"""Two serial output-cap observations under the recovered, fenced ledger."""
import argparse, hashlib, json, os, sqlite3, sys, time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.api_config import PROFILE_SHA256,endpoint_for_model
from industrial_agent.api_sizing import input_bytes
from industrial_agent.contract_probe import sha
from industrial_agent.provider import credential,read_usage
from industrial_agent.spending import SpendingBlocked,_reserve_controlled,persist,settle
from industrial_agent.spending_reconciliation import require_financial_clearance
from industrial_agent.recovery_scope_fence import require_recovered_scope

PURPOSE='boundary_output_cap_observation'
MODELS=['glm-5.3-flash','glm-5.3']
CAP=64


def filehash(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,data):
 with Path(p).open('x',encoding='utf8') as f:
  json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())


def prepare(directory):
 directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=False)
 original=Path('/opt/data/private/industrial-persistent/api_spending_control.json')
 cfg=json.loads(original.read_text());cfg['allowed_models']=MODELS;cfg['max_inflight']=1
 base=json.loads((ROOT/'artifacts/industrial/control_boundary_recollection_20261111/recovery_fence_baseline.json').read_text())
 cases=[]
 for model in MODELS:
  body={'model':model,'stream':False,'temperature':0,'max_tokens':CAP,'thinking':{'type':'enabled'},'reasoning_effort':'max',
        'messages':[{'role':'system','content':'This is a synthetic output-limit test. Output a long numbered list in Chinese without stopping early.'},
                    {'role':'user','content':'列出 500 个彼此不同的工业设备检查项目，每项都用完整句子解释。'}]}
  cases.append({'case_id':'cap_'+model,'model':model,'endpoint':endpoint_for_model(model),'body':body,
                'body_sha256':sha(body),'input_bytes':input_bytes(body['messages'],body)})
 plan={'schema':'glm_boundary_output_cap_v1','api_profile_sha256':PROFILE_SHA256,'cases':cases,
       'original_control_sha256':filehash(original),'max_calls':len(cases),
       'reservation_limit':sum(c['input_bytes']+CAP for c in cases),'serial':True,'automatic_retries':False,
       'authorization':'User explicitly confirmed this exact custom collection program is covered by enterprise GLM entitlement at no extra cost.',
       'interpretation':'Two bounded observations only; no proof for arbitrary inputs or full task.'}
 write(directory/'plan.json',plan);plan_sha=sha(plan);scope='boundary_output_cap:'+plan_sha
 # Baseline hashes bind the original historical journal and reservations.
 policy={'status':'accepted_for_exact_new_pilot','old_identities_complete':False,'historical_replay_permitted':False,
         'allowed_models':['glm-5.3','glm-5.3-flash'],'batch':cfg['batch_id'],'expires_unix':int(time.time())+7200,
         'historical_receipt_set_sha256':base['historical_receipt_set_sha256'],
         'historical_reservation_rows_sha256':base['historical_reservation_rows_sha256'],
         'allowed_exact_scopes':[{'model':m,'purpose':PURPOSE,'request_scope':scope,'task_scope':None} for m in MODELS]}
 write(directory/'scope_policy.json',policy)
 cfg['recovered_scope_policy']={'path':str(directory/'scope_policy.json'),'sha256':filehash(directory/'scope_policy.json')}
 write(directory/'control.json',cfg)
 auth={'user_authorized':True,'user_confirmation':'Enterprise contract covers this custom trajectory collection program without extra charges.',
       'plan_sha256':plan_sha,'expires_unix':policy['expires_unix'],
       'sha256':{str(p):filehash(p) for p in [directory/'plan.json',directory/'scope_policy.json',directory/'control.json',Path(__file__).resolve(),ROOT/'src/industrial_agent/spending.py',ROOT/'src/industrial_agent/recovery_scope_fence.py']}}
 write(directory/'authorization.json',auth)
 return {'plan_sha256':plan_sha,'max_calls':len(cases),'reservation_limit':plan['reservation_limit']}


def execute(directory):
 directory=Path(directory).resolve();auth=json.loads((directory/'authorization.json').read_text());plan=json.loads((directory/'plan.json').read_text());cfg=json.loads((directory/'control.json').read_text())
 if not auth.get('user_authorized') or time.time()>=auth['expires_unix'] or auth['plan_sha256']!=sha(plan):raise SpendingBlocked('authorization expired or plan changed')
 if any(filehash(path)!=expected for path,expected in auth['sha256'].items()):raise SpendingBlocked('source or plan changed')
 if cfg['paid_api_enabled'] is not False or cfg['max_inflight']!=1 or filehash('/opt/data/private/industrial-persistent/api_spending_control.json')!=plan['original_control_sha256']:raise SpendingBlocked('project controls changed')
 if [c['model'] for c in plan['cases']]!=MODELS or plan['api_profile_sha256']!=PROFILE_SHA256:raise SpendingBlocked('model or profile mismatch')
 scope='boundary_output_cap:'+sha(plan)
 ledger=Path(cfg['ledger_path']);journal=Path(cfg['receipt_directory'])
 with sqlite3.connect('file:'+str(ledger)+'?mode=ro',uri=True) as db:
  if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('ledger integrity or inflight')
  require_financial_clearance(db,cfg)
  for name,expected in db.execute('select filename,sha256 from receipt_hashes'):
   if filehash(journal/name)!=expected:raise SpendingBlocked('historical receipt mismatch')
  for c in plan['cases']:
   require_recovered_scope(db,cfg,model=c['model'],purpose=PURPOSE,request_scope=scope,task_scope=None)
 if (directory/'started.json').exists():raise SpendingBlocked('probe already started; reconcile without replay')
 write(directory/'started.json',{'plan_sha256':sha(plan),'time':time.time(),'no_automatic_retry':True})
 observations=[]
 for c in plan['cases']:
  body=c['body'];model=c['model'];size=input_bytes(body['messages'],body)
  if body['max_tokens']!=CAP or sha(body)!=c['body_sha256'] or size!=c['input_bytes'] or c['endpoint']!=endpoint_for_model(model):raise SpendingBlocked('case changed')
  key=credential(model)
  reservation=_reserve_controlled(cfg,model,size,CAP,body['messages'],body,purpose=PURPOSE,request_scope=scope,task_scope=None,
       probe={'plan_sha256':sha(plan),'case_id':c['case_id'],'max_calls':plan['max_calls'],'reservation_limit':plan['reservation_limit']})
  usage=None;status=None;failure=None;data=None
  try:
   with httpx.Client(timeout=300,transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False) as client:
    response=client.post(c['endpoint'],headers={'Authorization':'Bearer '+key},json=body)
   status=response.status_code
   if status!=200:raise ValueError('http_status_not_200')
   data=json.loads(json.dumps(response.json(),ensure_ascii=False).replace(key,'[REDACTED_KEY]'));usage=read_usage(data)
   persist(directory,{'reservation_id':reservation['id'],'event':'response','case_id':c['case_id'],'data':data,'body_sha256':c['body_sha256']})
   if data.get('model')!=model or usage is None or usage['completion_tokens']>CAP:raise ValueError('identity_or_output_cap_violation')
   finish=data['choices'][0].get('finish_reason')
   if finish!='length' or usage['completion_tokens']!=CAP:raise ValueError('cap_not_reached_or_finish_not_length')
   row={'model':model,'status':'cap_boundary_observed','usage':usage,'finish_reason':finish}
  except Exception as e:
   failure=type(e).__name__;row={'model':model,'status':'stopped','error_kind':failure,'http_status':status,'usage':usage}
  result=settle(reservation,usage,status,failure_reason=failure)
  if result.get('halt_reason') and not failure:failure='SettlementHalted';row.update(status='stopped',error_kind=failure)
  persist(directory,{'reservation_id':reservation['id'],'event':'observation','row':row,'no_trajectory':True})
  observations.append(row)
  if failure:break
 write(directory/'summary.json',{'observations':observations,'formal_output_acceptance':False,'formal_budget_acceptance':False})
 return observations


def main():
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('directory');args=p.parse_args()
 print(json.dumps(prepare(args.directory) if args.mode=='prepare' else execute(args.directory),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
