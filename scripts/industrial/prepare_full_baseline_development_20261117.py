"""Prepare exact external-expert scope for train-only paired whole episodes. No execute."""
import argparse,copy,json,time,sys,hashlib,subprocess,yaml
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from local_4b_identity import sha,version
import run_glm_accounting_only_20261114 as pilot
from industrial_agent.evaluation_pause_policy_20261117 import POLICY
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def read(p):return json.loads(Path(p).read_text())
def write(p,x):
 with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def main(output=None,budget_profile=None,first_pair_only=False):
 screen=read(BASE/'baseline_performance_v1/summary.json');selection=read(BASE/'baseline_performance_v1/plan.json')
 arm=screen['selected_candidate'];assert arm in ['thinking','example']
 out=Path(output).resolve() if output else BASE/'baseline_full_development_v1';out.mkdir(exist_ok=False)
 prior=BASE/'teacher3_interface_revision_v1';old=read(prior/'plan.json');plan=copy.deepcopy(old)
 budget=Path(budget_profile).resolve() if budget_profile else Path(old['budget_path']);candidate=yaml.safe_load(budget.read_text());reference=yaml.safe_load(Path(old['budget_path']).read_text());normalized=copy.deepcopy(candidate)
 assert normalized['generation']['max_no_progress_visits'] in [3,7]
 normalized['generation']['max_no_progress_visits']=reference['generation']['max_no_progress_visits']
 for key,value in [('expert_source_progress_policy','versioned_original_delivery_v1'),('expert_no_progress_policy','return_to_coordinator_v1')]:
  if key in normalized['generation']:assert normalized['generation'].pop(key)==value
 assert normalized==reference,'Only registered no-progress policies may change'
 request_limit=(2 if first_pair_only else 12)*120
 op='baseline_train_pairs_'+hashlib.sha256(str(out.resolve()).encode()).hexdigest()[:12]
 control=read(prior/'expert_control.json');fee=read(prior/'fee_policy.json');fee.update(operation_id=op,operation_root=str(out.resolve()),task_ids=[f'baseline_train_{phase}_{j:02d}' for phase in (['development'] if first_pair_only else ['development','confirmation']) for j in (range(1,2) if first_pair_only else range(1,4))],authorization_scope='Fee preference only; NEW exact egress approval still required')
 write(out/'fee_policy.json',fee);control['allowed_models']=['glm-5.3-flash'];control['operation_fee_waiver']={'path':str((out/'fee_policy.json').resolve()),'sha256':sha(out/'fee_policy.json')};write(out/'expert_control.json',control)
 files=copy.deepcopy(old['frozen_files']);files.update(pilot.source_hashes())
 paths=[Path(__file__),ROOT/'scripts/industrial/run_normal_primary_20261117.py',ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json',BASE/'baseline_performance_v1/summary.json',BASE/'baseline_performance_v1/plan.json',out/'fee_policy.json',out/'expert_control.json']
 paths += [budget,BASE/'baseline_performance_v1/final_regression.xml',BASE/'baseline_performance_v1/protocol.json',BASE/'baseline_performance_v1/original_boundary_audit.json',ROOT/'tests/industrial/test_baseline_development.py',ROOT/'tests/industrial/test_local_thinking.py']
 files.update({str(p.resolve()):sha(p) for p in paths});cases=[]
 template=read(prior/'case_01/plan.json')
 for phase,target in [('development',9.),('confirmation',11.)]:
  for j,c in enumerate(old['cases']):
   if first_pair_only and (phase!='development' or j!=0):continue
   for which in (['current',arm] if j%2==0 else [arm,'current']):
    case=copy.deepcopy(c)
    for key in ['prior_failed_attempt','previous_campaign_record','latest_campaign_record']:case.pop(key,None)
    case['development_source_template']={'task_id':c['public']['task_id'],'plan_path':str(prior/'plan.json'),'plan_sha256':sha(prior/'plan.json'),'new_train_condition_not_formal_eval':True}
    pub=case['public'];spec=case['private'];original_target=spec['normal_primary']['public_target'];pub['task_id']=spec['task_id']=f'baseline_train_{phase}_{j+1:02d}'
    pub['goal']=pub['goal'].replace(f'temperature_setpoint={original_target:g}',f'temperature_setpoint={target:g}');spec['split']='train';spec['normal_primary']['public_target']=target
    profile=spec['scenario']['recovery_profile'];spec['scenario']['seed']=171700+(0 if phase=='development' else 100)+j
    if 'target_setpoint' in profile:profile['target_setpoint']=target
    spec['scenario']['normal_initial_parameters']['temperature_setpoint']=target if profile['kind']=='cleanable_fouling' else target-2
    case.update(run_id=f'env_{op}_{len(cases)+1:02d}',local_development_arm=which,development_phase=phase)
    case['task_scope']=f"/opt/industrial-runtime/runs/{case['run_id']}/state.sqlite#task#1"
    if first_pair_only:
     latest=BASE/'baseline_full_development_v1';lp=read(latest/'plan.json');ls=read(latest/'summary.json');assert ls['n']==2 and ls['success_count']==0
     oldcase=next(x for x in lp['cases'][:2] if x['local_development_arm']==which);assert oldcase['public']==pub and oldcase['private']==spec
     ri=1 if which=='current' else 2;result=latest/f'case_{ri:02d}'/'result.json'
     linked=[latest/n for n in ['plan.json','summary.json','STOP_REQUESTED.json','QUALITY_PAUSE.json','started.json','explicit_user_egress_grant.json']]+[result,latest/f'case_{ri:02d}'/'raw.json']
     case['prior_guard3_attempt']={'operation_id':lp['operation_id'],'run_id':oldcase['run_id'],'arm':which,'old_failure_retained':True,'new_attempt_not_resume':True,'files':{str(x.resolve()):sha(x) for x in linked}}
     files.update(case['prior_guard3_attempt']['files'])
    cases.append(case)
    directory=out/f'case_{len(cases):02d}';directory.mkdir()
    scoped={**copy.deepcopy(template),**case,'models':{**template['models'],'coordinator':'Qwen3-4B:base'},'operator_stop_path':str((out/'STOP_REQUESTED.json').resolve()),'campaign_request_limit':request_limit,'budget_path':str(budget),'budget_sha256':sha(budget),'source_sha256':pilot.source_hashes()}
    write(directory/'plan.json',scoped);write(directory/'pilot_control.json',{**control,'operation_plan':str((directory/'plan.json').resolve())})
    for p in [directory/'plan.json',directory/'pilot_control.json']:files[str(p.resolve())]=sha(p)
 from operation_fee_waiver_20261114 import request_scope_check
 from industrial_agent.state.store import digest
 for i,case in enumerate(cases,1):
  directory=out/f'case_{i:02d}';cfg=read(directory/'pilot_control.json');scoped=read(directory/'plan.json')
  for role in ['monitoring','knowledge','workorder']:
   request_scope_check(cfg,'glm-5.3-flash','bounded_boundary_budget_pilot',f"/opt/industrial-runtime/runs/{case['run_id']}/{role}.api.jsonl",case['task_scope'],{}, {'plan_sha256':digest(scoped)})
 plan.update(status='prepared_requires_new_exact_approval',operation_id=op,model='Qwen3-4B:base',model_kind='local_development',stage='base',split='train',scope='paired_train_full_episode_development_confirmation',policy_version=version(None),cases=cases,training_example=selection['example'],campaign_request_limit=request_limit,budget_path=str(budget),budget_sha256=sha(budget),frozen_files=files,context_profile=str((ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json').resolve()),expires_unix=int(time.time())+7*86400)
 from industrial_agent.normal_prompt_20261117 import INTERFACE_GUIDANCE_VERSION
 plan['evaluation_protocol'].update(interface_guidance_version=INTERFACE_GUIDANCE_VERSION,no_progress_visits=candidate['generation']['max_no_progress_visits'],expert_source_progress_policy=candidate['generation'].get('expert_source_progress_policy'),expert_no_progress_policy=candidate['generation'].get('expert_no_progress_policy'),runtime_source_sha256=pilot.source_hashes(),local_development_candidate=arm,confirmation_gate='candidate program successes > control over first three paired conditions; otherwise pause',quality_pause_policy=POLICY,formal_baseline=False)
 plan['evaluation_protocol_sha256']=hashlib.sha256(json.dumps(plan['evaluation_protocol'],sort_keys=True).encode()).hexdigest();write(out/'plan.json',plan)
 scope={'operation_id':op,'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions','models':['glm-5.3-flash'],'coordinator':'local original Qwen3-4B, no remote coordinator','task_ids':list(dict.fromkeys(c['public']['task_id'] for c in cases)),'arms':['current',arm],'max_complete_attempts':len(cases),'max_provider_requests':request_limit,'max_task_tokens':1280000,'max_total_task_tokens':len(cases)*1280000,'max_input_bytes_per_request':128000,'expert_max_tokens':16384,'expert_reasoning_effort':'max','coordinator_max_tokens':4096,'serial':True,'automatic_retry':False,'confirmation_only_after_development_program_gain':not first_pair_only,'no_progress_visits':candidate['generation']['max_no_progress_visits'],'expert_source_progress_policy':candidate['generation'].get('expert_source_progress_policy'),'expert_no_progress_policy':candidate['generation'].get('expert_no_progress_policy'),'quality_pause_policy':POLICY,'immediate_stop':['engineering block','user STOP','new unknown usage'],'scope':'Public synthetic goal, runtime-visible history, tool schemas and necessary source excerpts. Private scoring conditions and credentials excluded.','excluded':['external independent review','formal dev9 or expanded baseline','original robustness42','SFT','GRPO','test'],'old_grants_reusable':False}
 write(out/'egress_scope_NOT_AUTHORIZED.json',scope)
 from run_normal_primary_20261117 import require_grant
 try:require_grant(out,BASE/'teacher3_expert_report_capacity_v1/explicit_user_egress_grant.json')
 except (FileNotFoundError,AssertionError):pass
 else:raise AssertionError('old grant accepted')
 write(out/'preparation.json',{'operation_id':op,'candidate':arm,'requests_sent':0,'started':False,'approved':False,'plan_sha256':sha(out/'plan.json'),'scope_sha256':sha(out/'egress_scope_NOT_AUTHORIZED.json'),'readonly_role_scope_checks_passed':len(cases)*3,'source_files':len(files),'software_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'execution_entry':'run_normal_primary_20261117.py execute OUTPUT --grant EXACT_NEW_GRANT','normal42_design':'not yet constructed or authorized; existing normal9 and robustness42 unchanged'})
 print(json.dumps(read(out/'preparation.json'),ensure_ascii=False))
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);parser.add_argument('--budget-profile',type=Path);parser.add_argument('--first-pair-only',action='store_true');args=parser.parse_args();main(args.out,args.budget_profile,args.first_pair_only)
