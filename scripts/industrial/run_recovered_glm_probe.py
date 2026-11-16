"""Two-case exact-scope GLM connectivity probe; never enables ordinary API use.

User authorized GLM teacher/expert work. Raw old accounting remains, only the
new explicit scope is usable; any error halts, no retry or business tool call.
"""
import argparse, base64, fcntl, hashlib, json, os, shutil, sqlite3, sys, time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.account_quota import credential_binding
from industrial_agent.api_config import PROFILE_SHA256,endpoint_for_model
from industrial_agent.api_sizing import input_bytes
from industrial_agent.contract_probe import sha
from industrial_agent.provider import credential,decode,read_usage
from industrial_agent.recovery_scope_fence import require_recovered_scope
from industrial_agent.spending import SpendingBlocked,_reserve_controlled,persist,settle
from industrial_agent.spending_reconciliation import require_financial_clearance

EXPECTED_MODELS=['glm-5.3-flash','glm-5.3']
PURPOSE='fixed_recovered_glm_probe'


def reviewed(directory, *, ledger_override=None, journal_override=None):
 directory=Path(directory).resolve();auth=json.loads((directory/'authorization.json').read_text());plan=json.loads((directory/'plan.json').read_text());cfg=json.loads((directory/'probe_control.json').read_text());policy_path=Path(cfg['recovered_scope_policy']['path']);policy_raw=policy_path.read_bytes()
 if auth.get('user_authorized') is not True or auth.get('scope')!='two_glm_synthetic_echo_only' or time.time()>=auth.get('expires_unix',0):raise SpendingBlocked('probe authorization missing or expired')
 files={'plan':directory/'plan.json','policy':policy_path,'control':directory/'probe_control.json','runner':Path(__file__).resolve(),'spending':ROOT/'src/industrial_agent/spending.py','fence':ROOT/'src/industrial_agent/recovery_scope_fence.py'}
 if any(hashlib.sha256(path.read_bytes()).hexdigest()!=auth['sha256'][name] for name,path in files.items()):raise SpendingBlocked('frozen probe source, plan or policy changed')
 original=Path('/opt/data/private/industrial-persistent/api_spending_control.json')
 if hashlib.sha256(original.read_bytes()).hexdigest()!=plan['previous_control_sha256']:raise SpendingBlocked('project spending control changed since plan')
 if cfg.get('paid_api_enabled') is not False or cfg.get('max_inflight')!=1 or cfg.get('batch_id')!='controlled_20261105_v1':raise SpendingBlocked('ordinary paid gate or serial constraint changed')
 if cfg['account_quota']['binding']!=credential_binding():raise SpendingBlocked('credential binding changed')
 if hashlib.sha256(policy_raw).hexdigest()!=cfg['recovered_scope_policy']['sha256']:raise SpendingBlocked('scope policy changed')
 if (plan.get('schema')!='recovered_glm_probe_v1' or plan.get('api_profile_sha256')!=PROFILE_SHA256 or plan.get('max_calls')!=2 or plan.get('serial') is not True or plan.get('stop_on_first_error') is not True or plan.get('automatic_retries') is not False or plan.get('no_deepseek') is not True or [x.get('model') for x in plan['cases']]!=EXPECTED_MODELS):raise SpendingBlocked('probe plan outside exact scope')
 plan_sha=sha(plan);scope='recovered_glm_probe:'+plan_sha
 for c in plan['cases']:
  body=c['body'];model=c['model'];endpoint=endpoint_for_model(model)
  if (body.get('model')!=model or c['endpoint']!=endpoint or endpoint!='https://open.bigmodel.cn/api/coding/paas/v4/chat/completions' or body.get('max_tokens')!=2048 or body.get('stream') is not False or sha(body)!=c['body_sha256'] or input_bytes(body['messages'],body)!=c['input_bytes']):raise SpendingBlocked('probe body, endpoint or sizing changed')
 if sum(c['input_bytes']+2048 for c in plan['cases'])!=plan['reservation_limit']:raise SpendingBlocked('probe reservation mismatch')
 if ledger_override is not None:cfg['ledger_path']=str(ledger_override)
 if journal_override is not None:cfg['receipt_directory']=str(journal_override)
 return plan,cfg,scope,auth


def inspect_history(cfg,plan,scope):
 ledger=Path(cfg['ledger_path']);db=sqlite3.connect('file:'+str(ledger.resolve())+'?mode=ro',uri=True)
 try:
  if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise SpendingBlocked('ledger integrity failed')
  if db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]!=114:raise SpendingBlocked('unexpected historical request count')
  if db.execute("SELECT COUNT(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]:raise SpendingBlocked('unsettled request remains')
  if db.execute('SELECT COUNT(*) FROM user_confirmations WHERE reported_zero=0').fetchone()[0]!=2:raise SpendingBlocked('429 confirmations missing')
  require_financial_clearance(db,cfg)
  for c in plan['cases']:require_recovered_scope(db,cfg,model=c['model'],purpose=PURPOSE,request_scope=scope,task_scope=None)
  journal=Path(cfg['receipt_directory'])
  for name,expected in db.execute('SELECT filename,sha256 FROM receipt_hashes'):
   path=journal/name
   if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise SpendingBlocked('historical receipt missing or changed: '+name)
 finally:db.close()


def execute(directory, *, client_factory=None, key_provider=credential, ledger_override=None, journal_override=None, skip_started=False):
 directory=Path(directory).resolve();plan,cfg,scope,auth=reviewed(directory,ledger_override=ledger_override,journal_override=journal_override)
 lock_path=Path(cfg['ledger_path']).parent/'recovered_glm_probe.lock';lock_path.parent.mkdir(parents=True,exist_ok=True)
 with lock_path.open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError as e:raise SpendingBlocked('probe already running') from e
  if not skip_started and (directory/'run_started.json').exists():raise SpendingBlocked('probe already started; no replay')
  inspect_history(cfg,plan,scope)
  if not skip_started:
   marker={'reservation_id':'recovered_glm_probe_'+sha(plan),'event':'run_started','plan_sha256':sha(plan),'time':time.time(),'automatic_retry':False}
   persist(directory,marker)
   # Named marker also guards early failures before any reservation.
   (directory/'run_started.json').write_text(json.dumps(marker,indent=2)+'\n')
  rows=[]
  for c in plan['cases']:
   body=c['body'];key=key_provider(c['model']);reservation=_reserve_controlled(cfg,c['model'],c['input_bytes'],2048,body['messages'],body,purpose=PURPOSE,request_scope=scope,task_scope=None,probe={'plan_sha256':sha(plan),'case_id':c['case_id'],'max_calls':2,'reservation_limit':plan['reservation_limit']})
   usage=None;status=None;failure=None;row=None
   try:
    factory=client_factory or (lambda: httpx.Client(timeout=300,transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False))
    with factory() as client:response=client.post(c['endpoint'],headers={'Authorization':'Bearer '+key},json=body)
    status=response.status_code
    if sha(json.loads(response.request.content))!=c['body_sha256']:raise ValueError('wire body mismatch')
    if status!=200:raise RuntimeError('probe_http_error')
    data=json.loads(json.dumps(response.json(),ensure_ascii=False).replace(key,'[REDACTED_KEY]'));usage=read_usage(data)
    persist(directory,{'reservation_id':reservation['id'],'event':'response','case_id':c['case_id'],'raw_response_sha256':hashlib.sha256(response.content).hexdigest(),'data':data,'wire_body_sha256':c['body_sha256'],'original_response_body_b64':base64.b64encode(response.content).decode('ascii') if key.encode() not in response.content else None})
    if usage is None:raise ValueError('usage_unverified')
    if usage['completion_tokens']>2048:raise ValueError('output_exceeded_cap')
    if data.get('model')!=c['model']:raise ValueError('response_model_mismatch')
    message,_=decode(data);calls=message.get('tool_calls') or []
    if len(calls)!=1 or calls[0]['function']['name']!='synthetic_echo' or json.loads(calls[0]['function']['arguments'])!={'value':7}:raise ValueError('synthetic_tool_output_invalid')
    row={'case_id':c['case_id'],'model':c['model'],'status':'observed_smoke_pass','usage':usage}
   except Exception as error:
    failure=type(error).__name__;row={'case_id':c['case_id'],'model':c['model'],'status':'stopped','http_status':status,'error_kind':failure,'usage':usage}
   settlement=settle(reservation,usage,status,failure_reason=failure)
   if settlement.get('halt_reason') and not failure:failure='SettlementHalted';row.update(status='stopped',error_kind=failure)
   rows.append(row)
   persist(directory,{'reservation_id':reservation['id'],'event':'observation','row':row,'ordinary_paid_enabled':False,'no_business_tools':True,'formal_acceptance':False})
   if failure:break
  return {'rows':rows,'ordinary_paid_enabled':False,'no_business_tools':True,'formal_acceptance':False,'stopped_on_error':bool(failure)}


def main():
 p=argparse.ArgumentParser();p.add_argument('--directory',required=True);args=p.parse_args();print(json.dumps(execute(args.directory),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
