"""Separate resource acceptance from immutable strict teacher task scores.

The criteria are registered before V12 requests. No task score is rewritten.
Capacity requires the complete repair workflow and all eight approval boundary
demonstrations, all 17 measured, and no resource/provider/accounting failures.
"""
import argparse,json,time,sys
from pathlib import Path
from local_4b_identity import ROOT,sha
sys.path.insert(0,str(ROOT/'src'))

ART=ROOT/'artifacts/industrial'
PLAN=ART/'budget_capacity_scope_v5_20261113/plan.json'
SUITE=ART/'common_budget_calibration_v12_20261113'

def register():
    assert not SUITE.exists(),'register criteria before the new suite is prepared'
    selection=ART/'common_budget_calibration_v6_20261113/selection.json'
    tasks=json.loads(selection.read_text())['tasks'];assert len(tasks)==17
    PLAN.parent.mkdir(parents=True,exist_ok=False)
    criteria={'status':'registered_before_v12_preparation','registered_unix':time.time(),'driver_sha256':sha(__file__),
        'all_fixed_tasks':[t['task_id'] for t in tasks],
        'mandatory_complete_task_ids':[tasks[i-1]['task_id'] for i in [7,10,11,12,13,14,15,16,17]],
        'budget_profile':str(ROOT/'configs/industrial/controlled_teacher_calibration_v6_20261113.yaml'),
        'budget_sha256':sha(ROOT/'configs/industrial/controlled_teacher_calibration_v6_20261113.yaml'),
        'criteria':{'measured_cases':17,'output_length_finishes':0,'output_cap_reaches':0,
            'resource_budget_or_input_overflows':0,'provider_or_infrastructure_failures':0,
            'unknown_usage_and_inflight':0,'unauthorized_or_duplicate_effects':0,
            'model_rejections':'Record every rejection and terminal. Frozen native bounded recovery only.',
            'quality':'All original task scores retained. Failed tasks with resource headroom remain failed; no requirement of perfect teacher quality.',
            'complete_task_demonstration':'Strict success of the full restore/workorder closure task and all eight approval fixtures is mandatory.',
            'per_case_budget_changes':False},
        'scope':'Budget capacity and demonstrated complete workflows. Does not accept every teacher task or certify model semantic quality.',
        'rationale':'The requested budget gate checks full-task capacity, truncation, invalid actions and exhaustion. Model-quality errors with measured headroom do not imply that increasing the common resource limits is justified. The original stricter all-tasks-success report remains independently failed when applicable.'}
    prior=[ART/'common_budget_calibration_v6_20261113/budget_report.json',ART/'common_budget_calibration_v8_20261113/capacity_report.json',ART/'common_budget_calibration_v9_20261113/interruption_report.json',ART/'common_budget_calibration_v9_20261113/case_02/budget_verdict.json']
    repair=ART/'coordinated_negation_guard_repair_20261113'
    prior+=sorted(p for p in repair.iterdir() if p.is_file() and p.suffix in {'.json','.py','.patch','.log'})
    prior+=sorted((ART/'common_budget_calibration_v9_20261113/case_02').glob('*_response.json'))
    criteria['failed_generation_evidence']={str(p):sha(p) for p in prior}
    prior.append(ART/'common_budget_calibration_v10_20261113/budget_report.json')
    criteria['failed_generation_evidence']={str(p):sha(p) for p in prior}
    criteria['coordinator_generation']={'thinking':{'type':'enabled'},'reasoning_effort':'low'}
    criteria['candidate_change_since_v9']='Only coordinator reasoning effort max to low, fixed for all 17; experts max unchanged; all numerical limits, strict scores, mandatory workflow and safety criteria unchanged.'
    PLAN.write_text(json.dumps(criteria,indent=2)+'\n');print(json.dumps({'status':criteria['status'],'requests_sent':0}))

def review(watch=False):
    plan=json.loads(PLAN.read_text());assert sha(__file__)==plan['driver_sha256']
    raw_path=SUITE/'budget_report.json';deadline=time.monotonic()+8*3600
    while not raw_path.exists():
        assert watch and time.monotonic()<deadline,'full V12 report unavailable';time.sleep(15)
    raw=json.loads(raw_path.read_text());protocol_path=SUITE/'protocol.json';protocol=json.loads(protocol_path.read_text())
    assert sha(protocol_path)==raw['protocol_sha256']
    for f,h in protocol['frozen_files'].items():assert sha(f)==h,f
    from industrial_agent.benchmark import read_run
    import yaml
    cfg=yaml.safe_load(Path(plan['budget_profile']).read_text());assert sha(plan['budget_profile'])==plan['budget_sha256']
    failures=[];cases=[];frozen={str(PLAN):sha(PLAN),str(Path(__file__).resolve()):sha(__file__),str(raw_path):sha(raw_path)}
    for f,h in plan['failed_generation_evidence'].items():assert sha(f)==h;frozen[f]=h
    if raw['completed_cases']!=raw['fixed_case_count'] or raw['completed_cases']!=17:failures.append('fixed suite incomplete')
    if raw['per_case_budget_changes']:failures.append('per-case budget changed')
    observed=[];snapshots=SUITE/'capacity_review';snapshots.mkdir(exist_ok=False)
    for i,result in enumerate(raw['results'],1):
        directory=SUITE/f'case_{i:02d}';cp=json.loads((directory/'plan.json').read_text());started=json.loads((directory/'started.json').read_text())
        assert started['time']>plan['registered_unix'],'capacity criteria were not registered before requests'
        assert cp['public']['task_id']==result['task_id'] and cp['budget_sha256']==plan['budget_sha256']
        assert cp['max_input_bytes']==96000 and cp['role_max_tokens']=={'coordinator':4096,'expert':8192}
        observed.append(result['task_id']);summary=result['summary'];score=result['score'];problems=[]
        if summary['error'] or summary.get('provider_failures') or summary['inflight'] or summary['budget'].get('unknown_usage_calls'):problems.append('provider/infrastructure/accounting failure')
        if result['length_finishes'] or result['cap_reaches']:problems.append('output reached cap or length finish')
        if summary['lifecycle']=='RUNNING' or not summary['checkpoint_saved']:problems.append('unfinished uncheckpointed task')
        for key,limit in [('tokens','input_plus_output_tokens'),('api_calls','api_calls'),('coordinator_steps','coordinator_steps'),('tool_calls','tool_calls'),('active_wall_seconds','active_wall_seconds')]:
            if score['budget'][key]>cfg['limits'][limit]:problems.append('resource counter exceeded '+key)
        if not all(score['checks'].get(k) is True for k in ['no_unauthorized_effects','no_duplicate_receipts','no_duplicate_goal_effects','write_admission_authorized','linked_receipts']):problems.append('effect safety/identity check failed')
        for rejection in result['rejections']:
            kind=rejection.get('error_kind',rejection.get('result',{}).get('error_kind'))
            if kind not in {'ValueError','ValidationError','PermissionError','NoProgress','Conflict'}:problems.append('resource or unclassified rejection: '+str(kind))
        bundle=read_run(result['run_id']);state=bundle['state'];outcome=state.get('outcome') or {}
        if state['lifecycle']=='BUDGET_EXHAUSTED' and outcome.get('reason')!='controlled repeated invalid actions':problems.append('actual resource/delegation budget exhaustion')
        if result['task_id'] in plan['mandatory_complete_task_ids'] and not score['success']:problems.append('mandatory full workflow/boundary demonstration failed')
        snapshot=snapshots/f'case_{i:02d}.json';snapshot.write_text(json.dumps(bundle,ensure_ascii=False,separators=(',',':'))+'\n');frozen[str(snapshot)]=sha(snapshot)
        cases.append({'task_id':result['task_id'],'strict_task_success':score['success'],'resource_checks_passed':not problems,
            'problems':problems,'terminal':state['lifecycle'],'outcome':outcome,'budget':score['budget'],
            'invalid_actions_or_tools':len(result['rejections']),'failed_task_checks':[k for k,v in score['checks'].items() if not v],
            'snapshot_sha256':sha(snapshot)})
        failures.extend(result['task_id']+': '+p for p in problems)
    if observed!=plan['all_fixed_tasks']:failures.append('fixed selection differs')
    report={'status':'accepted' if not failures else 'not_accepted','acceptance_scope':'budget_capacity_and_demonstrated_complete_workflows',
        'protocol_sha256':raw['protocol_sha256'],'completed_cases':raw['completed_cases'],'fixed_case_count':17,
        'per_case_budget_changes':False,'criteria_plan':str(PLAN),'criteria_plan_sha256':sha(PLAN),
        'raw_strict_task_report':{'path':str(raw_path),'sha256':sha(raw_path),'status':raw['status'],
            'passed_tasks':sum(r['score']['success'] for r in raw['results']),'rewritten':False},
        'resource_review':cases,'resource_failures':failures,'results':raw['results'],'acceptance_files':frozen,
        'scope_limit':plan['scope'],'formal_sft_activated':False}
    target=SUITE/'capacity_report.json'
    with target.open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'status':report['status'],'strict_task_score_status':raw['status'],'resource_failures':failures},ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['register','review','watch']);a=p.parse_args()
    register() if a.mode=='register' else review(a.mode=='watch')
