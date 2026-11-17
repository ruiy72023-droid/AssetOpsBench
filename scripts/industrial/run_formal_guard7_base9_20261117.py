"""New fixed dev9 baseline; prior train probes are optional, never launch gates."""
import argparse,copy,hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from local_4b_identity import sha
import run_normal_primary_20261117 as driver
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def read(p):return json.loads(Path(p).read_text())
def write(p,x):
 with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def prepare(out):
 template=BASE/'baseline_guard7_handoff_pair_v1';prior=read(template/'plan.json');check=read(BASE/'no_progress7_handoff_v1/checkpoint.json')
 assert check['related_tests_passed']==128 and check['scripted_complete_train_paths']==8
 for name,h in check['files'].items():assert sha(name)==h,name
 data=ROOT/'data/industrial/normal_primary_20261117';manifest=read(data/'manifest.json')
 for name,h in manifest['hashes'].items():assert sha(data/name)==h
 pubs={v['task_id']:v for v in map(json.loads,(data/'public.jsonl').read_text().splitlines())}
 tasks=[v for v in map(json.loads,(data/'private.jsonl').read_text().splitlines()) if v['split']=='dev'];assert len(tasks)==9
 out.mkdir(exist_ok=False);op='normal_base_guard7_'+hashlib.sha256(str(out.resolve()).encode()).hexdigest()[:12]
 fee=read(template/'fee_policy.json');fee.update(operation_id=op,operation_root=str(out.resolve()),task_ids=[v['task_id'] for v in tasks]);write(out/'fee_policy.json',fee)
 cfg=read(template/'expert_control.json');cfg['operation_fee_waiver']={'path':str((out/'fee_policy.json').resolve()),'sha256':sha(out/'fee_policy.json')};write(out/'expert_control.json',cfg)
 files=copy.deepcopy(prior['frozen_files']);files.update({str(Path(__file__).resolve()):sha(__file__),str(out/'fee_policy.json'):sha(out/'fee_policy.json'),str(out/'expert_control.json'):sha(out/'expert_control.json')});files.update(check['files'])
 for name in ['manifest.json','public.jsonl','private.jsonl']:files[str(data/name)]=sha(data/name)
 scoped_template=read(template/'case_01/plan.json');cases=[]
 oldroot=BASE/'base9_budget_revision';oldplan=read(oldroot/'plan.json')
 for i,spec in enumerate(tasks,1):
  pub=pubs[spec['task_id']];oldcase=next(c for c in oldplan['cases'] if c['public']['task_id']==pub['task_id']);assert oldcase['public']==pub
  linked=[oldroot/'plan.json',oldroot/'STOP_REQUESTED.json'];result=oldroot/f'case_{i:02d}/result.json'
  if result.exists():linked.append(result)
  record={'operation_id':oldplan['operation_id'],'run_id':oldcase['run_id'],'old_result_retained':True,'same_task_new_protocol_attempt':True,'files':{str(p):sha(p) for p in linked}}
  run=f'env_{op}_{i:02d}';case={'public':pub,'private':spec,'run_id':run,'task_scope':f'/opt/industrial-runtime/runs/{run}/state.sqlite#task#1','previous_baseline_attempt':record};cases.append(case);files.update(record['files'])
  d=out/f'case_{i:02d}';d.mkdir();scoped={**copy.deepcopy(scoped_template),**case,'campaign_request_limit':1080,'operator_stop_path':str(out/'STOP_REQUESTED.json')}
  for key in ['local_development_arm','development_phase','prior_guard3_attempt','development_source_template']:scoped.pop(key,None)
  write(d/'plan.json',scoped);write(d/'pilot_control.json',{**cfg,'operation_plan':str(d/'plan.json')})
  for name in ['plan.json','pilot_control.json']:files[str(d/name)]=sha(d/name)
 from operation_fee_waiver_20261114 import request_scope_check
 from industrial_agent.state.store import digest
 for i,c in enumerate(cases,1):
  d=out/f'case_{i:02d}';scoped=read(d/'plan.json');casecfg=read(d/'pilot_control.json')
  for role in ['monitoring','knowledge','workorder']:request_scope_check(casecfg,'glm-5.3-flash','bounded_boundary_budget_pilot',f"/opt/industrial-runtime/runs/{c['run_id']}/{role}.api.jsonl",c['task_scope'],{}, {'plan_sha256':digest(scoped)})
 plan=copy.deepcopy(prior);plan.update(status='frozen_formal_dev9_pending_exact_approval',operation_id=op,model_kind='untrained_base',scope='normal_primary_dev9_guard7',split='dev',cases=cases,campaign_request_limit=1080,frozen_files=files,expires_unix=int(time.time())+7*86400,coordinator_generation_options={'enable_thinking':True},execution_entry=str(Path(__file__).resolve()))
 for key in ['training_example']:plan.pop(key,None)
 plan['evaluation_protocol'].update(selection='all nine predeclared normal dev cases, no quality filtering',enable_thinking=True,formal_baseline=True,local_development_candidate=None,confirmation_gate=None,launch_requires_successful_train_probe=False,model_gain_claimed=False)
 plan['evaluation_protocol_sha256']=hashlib.sha256(json.dumps(plan['evaluation_protocol'],sort_keys=True).encode()).hexdigest();write(out/'plan.json',plan)
 scope=read(template/'egress_scope_NOT_AUTHORIZED.json');scope.update(operation_id=op,task_ids=[c['public']['task_id'] for c in cases],split='dev',max_complete_attempts=9,max_provider_requests=1080,max_total_task_tokens=11520000,coordinator='local original Qwen3-4B; thinking=true; unchanged weights',formal_baseline=True,scope='Public synthetic task, visible runtime state/history, tools and necessary manual excerpts only. No private scoring conditions or credentials.',excluded=['external independent review','original robustness42','SFT','GRPO','test'])
 for key in ['arms','confirmation_only_after_development_program_gain']:scope.pop(key,None)
 write(out/'egress_scope_NOT_AUTHORIZED.json',scope)
 for old in [BASE/'baseline_full_development_v1/explicit_user_egress_grant.json',BASE/'teacher3_expert_report_capacity_v1/explicit_user_egress_grant.json']:
  try:driver.require_grant(out,old)
  except AssertionError:pass
  else:raise AssertionError('old grant accepted')
 for name,h in files.items():assert sha(name)==h,name
 report={'status':'formal_dev9_prepared_pending_exact_approval','operation_id':op,'cases':9,'frozen_files_verified':len(files),'role_scope_checks':27,'old_grants_rejected':True,'requests':0,'started':False,'plan_sha256':sha(out/'plan.json'),'scope_sha256':sha(out/'egress_scope_NOT_AUTHORIZED.json'),'train_pair_not_a_precondition':True,'semantic_review':'program-success trajectories remain pending separately approved independent knowledge-use review; no automatic primary-success claim'};write(out/'preparation.json',report);print(json.dumps(report,ensure_ascii=False))
def execute(out,grant):
 plan=driver.require_grant(out,grant);assert plan['split']=='dev' and plan['model_kind']=='untrained_base' and len(plan['cases'])==9 and plan['coordinator_generation_options']=={'enable_thinking':True}
 import industrial_agent.backends as backends
 original=backends.LocalHTTPBackend
 class FixedThinking(original):
  def __init__(self,*args,**kw):
   if kw.get('generation_options'):raise ValueError('unexpected formal generation override')
   kw['generation_options']={'enable_thinking':True};super().__init__(*args,**kw)
 backends.LocalHTTPBackend=FixedThinking
 try:return driver.execute(out,grant)
 finally:backends.LocalHTTPBackend=original
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output',type=Path);p.add_argument('--grant',type=Path);a=p.parse_args()
 if a.mode=='execute' and not a.grant:p.error('exact new grant required')
 result=prepare(a.output.resolve()) if a.mode=='prepare' else execute(a.output.resolve(),a.grant.resolve())
 if result is not None:print(json.dumps(result,ensure_ascii=False))
