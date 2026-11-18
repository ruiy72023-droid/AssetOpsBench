"""Prepare a new direct dev9 round after local engineering fixes; never run old grants."""
import argparse,copy,hashlib,json,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from local_4b_identity import sha,version as version4,REVISION as REVISION4
from industrial_agent.coordinator_readiness_20261118 import VERSION
from industrial_agent.evaluation_pause_policy_20261117 import POLICY
import run_normal_primary_20261117 as driver
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
LOCAL=BASE/'coordinator_readiness_20261118_v1'
GENERATION={'enable_thinking':True,'temperature':.6,'top_p':.95,'top_k':20,'min_p':0,'seed':73}
def read(p):return json.loads(Path(p).read_text())
def write(p,x):
 with Path(p).open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def prepare(size):
 import yaml
 prior=BASE/'base9_guard7_direct_v1';old=read(prior/'plan.json');oldsum=read(prior/'summary.json')
 assert oldsum['n']==2 and oldsum['unstarted_count']==7 and (prior/'STOP_REQUESTED.json').exists()
 checks=read(LOCAL/'completed_boundary_audit.json');assert [r['frozen_files_verified'] for r in checks['plans']]==[225,261,600,634]
 final=read(LOCAL/'final_scripted/report.json');assert final['status']=='passed' and len(final['cases'])==4
 cap=read(LOCAL/'native_token_capacity.json');assert cap['all_within_native_reserve'] and cap['model_calls']==0
 output=BASE/f'base9_readiness_{size.lower()}_direct_v1';output.mkdir(exist_ok=False)
 op='normal_base_readiness_'+size.lower()+'_'+hashlib.sha256(str(output.resolve()).encode()).hexdigest()[:12]
 budget=ROOT/'configs/industrial/normal_readiness_native_20261118.yaml';bc=yaml.safe_load(budget.read_text())
 assert bc['limits']==yaml.safe_load(Path(old['budget_path']).read_text())['limits']
 fee=read(prior/'fee_policy.json');fee.update(operation_id=op,operation_root=str(output.resolve()));write(output/'fee_policy.json',fee)
 control=read(prior/'expert_control.json');control['operation_fee_waiver']={'path':str((output/'fee_policy.json').resolve()),'sha256':sha(output/'fee_policy.json')};write(output/'expert_control.json',control)
 context=ROOT/f'configs/industrial/qwen3_{size.lower()}_native_inference_20261118.json'
 if size=='4B':revision=REVISION4;policy=version4(None)
 else:
  from local_8b_identity import REVISION as REVISION8,version as version8
  revision=REVISION8;policy=version8()
 files=copy.deepcopy(old['frozen_files']);files.update(driver.pilot.source_hashes())
 extra=[Path(__file__),ROOT/'scripts/industrial/run_normal_primary_20261117.py',ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'scripts/industrial/local_4b_identity.py',ROOT/'scripts/industrial/local_8b_identity.py',context,budget,output/'fee_policy.json',output/'expert_control.json',LOCAL/'direct_final_regression.xml',LOCAL/'completed_boundary_audit.json',LOCAL/'final_scripted/report.json',LOCAL/'native_token_capacity.json',LOCAL/'local_probe/LOCAL_SCREEN_CLOSED.json',LOCAL/'8b_identity.json',prior/'summary.json',prior/'QUALITY_PAUSE.json',prior/'STOP_REQUESTED.json',prior/'started.json']
 extra+=sorted((ROOT/'tests/industrial').glob('test_coordinator_readiness_20261118.py'))
 files.update({str(p.resolve()):sha(p) for p in extra})
 template=read(prior/'case_01/plan.json');cases=[]
 for i,c in enumerate(old['cases'],1):
  z=copy.deepcopy(c);z['previous_guard7_round']={'operation_id':old['operation_id'],'run_id':c['run_id'],'old_executed':i<=2,'old_failed_results_retained':True,'prior_unstarted_case_now_in_new_round':i>2}
  z['run_id']=f'env_{op}_{i:02d}';z['task_scope']=f"/opt/industrial-runtime/runs/{z['run_id']}/state.sqlite#task#1";cases.append(z)
  d=output/f'case_{i:02d}';d.mkdir()
  scoped={**copy.deepcopy(template),**z,'models':{**template['models'],'coordinator':f'Qwen3-{size}:base'},'operator_stop_path':str(output/'STOP_REQUESTED.json'),'campaign_request_limit':1080,'budget_path':str(budget),'budget_sha256':sha(budget),'source_sha256':driver.pilot.source_hashes()}
  write(d/'plan.json',scoped);write(d/'pilot_control.json',{**control,'operation_plan':str(d/'plan.json')})
  files.update({str((d/n).resolve()):sha(d/n) for n in ['plan.json','pilot_control.json']})
 from operation_fee_waiver_20261114 import request_scope_check
 from industrial_agent.state.store import digest
 for i,c in enumerate(cases,1):
  d=output/f'case_{i:02d}'
  for role in ['monitoring','knowledge','workorder']:
   request_scope_check(read(d/'pilot_control.json'),'glm-5.3-flash','bounded_boundary_budget_pilot',f"/opt/industrial-runtime/runs/{c['run_id']}/{role}.api.jsonl",c['task_scope'],{}, {'plan_sha256':digest(read(d/'plan.json'))})
 plan=copy.deepcopy(old);plan.update(status='prepared_new_direct_dev9_requires_exact_grant',operation_id=op,model=f'Qwen3-{size}:base',revision=revision,policy_version=policy,model_kind='untrained_base',stage='base',split='dev',scope=f'normal_dev9_readiness_{size.lower()}',cases=cases,budget_path=str(budget),budget_sha256=sha(budget),context_profile=str(context),runtime_variant=VERSION,coordinator_generation_options=GENERATION,frozen_files=files,campaign_request_limit=1080,expires_unix=int(time.time())+7*86400,execution_entry=str(Path(__file__).resolve()))
 protocol=plan['evaluation_protocol'];protocol.update(interface_guidance_version=VERSION,runtime_source_sha256=driver.pilot.source_hashes(),coordinator_model=plan['model'],base_revision=revision,context=32768,context_profile_sha256=sha(context),enable_thinking=True,temperature=.6,top_p=.95,top_k=20,min_p=0,coordinator_generation=GENERATION,coordinator_max_tokens=4096,local_development_candidate=None,confirmation_gate=None,launch_requires_successful_train_probe=False,formal_baseline=True,model_gain_claimed=False,selection='all original normal9 cases once, no filtering; fresh disclosed protocol, previously analyzed dev, no untouched-generalization claim',expert_input_presentation='source_preserving_typed_gap_advisory_v1',input_presentation=VERSION,technical_readiness_sha256=sha(LOCAL/'native_token_capacity.json'))
 plan['evaluation_protocol_sha256']=hashlib.sha256(json.dumps(protocol,sort_keys=True).encode()).hexdigest();write(output/'plan.json',plan)
 scope=read(prior/'egress_scope_NOT_AUTHORIZED.json');scope.update(operation_id=op,coordinator=f'local original Qwen3-{size}; native32768; thinking; temperature0.6/top_p0.95/top_k20/min_p0; output4096; unchanged weights',coordinator_generation=GENERATION,runtime_variant=VERSION,no_progress_visits=7,quality_pause_policy=POLICY,automatic_model_switch=False,additional_model_round_not_authorized=True,formal_baseline=True,split='dev')
 scope['excluded']=scope['excluded']+['other coordinator model round','automatic rerun','further local selection comparisons']
 write(output/'egress_scope_NOT_AUTHORIZED.json',scope)
 for oldgrant in [prior/'explicit_user_egress_grant.json',BASE/'baseline_full_development_v1/explicit_user_egress_grant.json']:
  try:driver.require_grant(output,oldgrant)
  except AssertionError:pass
  else:raise AssertionError('old grant incorrectly accepted')
 for name,h in files.items():assert sha(name)==h,name
 prep={'status':'ready_for_exact_scope_review_not_started','operation_id':op,'model':plan['model'],'tasks':9,'source_files_verified':len(files),'role_scope_checks':27,'old_grants_rejected':True,'new_external_requests':0,'approved':False,'started':False,'automatic_8b_switch':False,'plan_sha256':sha(output/'plan.json'),'scope_sha256':sha(output/'egress_scope_NOT_AUTHORIZED.json'),'software_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'technical_limit':'8B weights verified; actual 8B service load/health and native task context must be checked before any separately approved 8B execute. No 8B performance evidence.' if size=='8B' else 'Technical fixes do not establish strategic improvement; measure full episodes.'}
 write(output/'preparation.json',prep);print(json.dumps(prep,ensure_ascii=False),flush=True)
 return prep

def execute(out,grant):
 out=Path(out).resolve();plan=driver.require_grant(out,grant)
 assert plan['runtime_variant']==VERSION and plan['coordinator_generation_options']==GENERATION
 assert plan['split']=='dev' and plan['model_kind']=='untrained_base' and len(plan['cases'])==9
 assert plan['model'] in ['Qwen3-4B:base','Qwen3-8B:base']
 return driver.execute(out,grant)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('--size',choices=['4B','8B'],default='4B');p.add_argument('--out',type=Path);p.add_argument('--grant',type=Path);a=p.parse_args()
 if a.mode=='execute' and (not a.out or not a.grant):p.error('execute needs concrete out and exact new grant')
 prepare(a.size) if a.mode=='prepare' else print(json.dumps(execute(a.out,a.grant)))
