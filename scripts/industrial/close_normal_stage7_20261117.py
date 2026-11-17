"""Close all nine real baseline dispositions and stop before training."""
import collections,json,sqlite3,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'))
from local_4b_identity import sha
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def read(p):return json.loads(p.read_text())
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def accounting(directory):
    manifest=read(directory/'plan.json') if (directory/'expert_control.json').exists() else read(directory/'manifest.json')
    cfg=read(directory/('expert_control.json' if (directory/'expert_control.json').exists() else 'review_control.json'))
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=[dict(r) for r in db.execute('SELECT o.*,r.actual,r.status FROM operation_accounting o JOIN reservations r ON r.id=o.reservation_id WHERE o.operation_id=?',(manifest['operation_id'],))]
        assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]==0
    assert all(type(r['actual']) is int and r['status']=='http_200' and json.loads(r['usage_json'])['total_tokens']==r['actual'] for r in rows)
    return {'operation_id':manifest['operation_id'],'requests':len(rows),'known_tokens':sum(r['actual'] for r in rows),'unknown_usage':0,'inflight':0,'by_model':dict(collections.Counter(r['model'] for r in rows)),'platform_currency_bill_verified':False}
def main():
    operation=BASE/'base9_budget_revision';summary=read(operation/'summary.json');plan=read(operation/'plan.json')
    assert (operation/'OPERATION_CLOSED.json').exists() and summary['status']=='completed_normal_base' and summary['n']==summary['expected_n']==9
    source=read(operation/'knowledge_review_package/review_plan_NOT_AUTHORIZED.json');semantic={};review=operation/'knowledge_deepseek_review';reviews=[]
    if source['rows']:
        judged=read(review/'semantic_summary.json');assert judged['status']=='independent_semantic_review_completed'
        by_row={j['row']:j for j in judged['judgments']}
        for e in source['episodes']:semantic[e['task_id']]=by_row[e['rows_0based'][0]]
        reviews.append(review)
    for h in source['held_episodes']:semantic[h['task_id']]={'verdict':h['semantic_verdict'],'reason':h['reason'],'evidence_refs':[]}
    rows=[]
    for i,r in enumerate(summary['results'],1):
        assert not r['stop_reasons']
        case=operation/f'case_{i:02d}';raw=read(case/'raw.json');assert sha(case/'raw.json')==r['raw_sha256']
        judgment=semantic[r['task_id']];passed=r['success'] and judgment['verdict']=='acceptable'
        actions=[e['action'] for e in raw['trace'] if e['kind']=='coordinator_action'];rejections=[e for e in raw['trace'] if e['kind']=='action_rejected']
        local=case/'coordinator.local.jsonl';events=[json.loads(l) for l in local.read_text().splitlines()] if local.exists() else []
        responses=[e['data'] for e in events if e['kind']=='local_raw_response']
        local_tokens=sum(e.get('usage',{}).get('total_tokens',0) for e in responses)
        expert_responses=[]
        for response_path in case.glob('*_response.json'):
            data=read(response_path);payload=data.get('data',{});choices=payload.get('choices',[])
            if choices:expert_responses.append({'role':data.get('role'),'finish_reason':choices[0].get('finish_reason'),'usage':payload.get('usage',{})})
        raw_retrieval=any(e['kind']=='tool_result' and e.get('name')=='search_fault_docs' and e.get('result',{}).get('status')=='MATCHED' for e in raw['trace'])
        # Existing score phases conjoin retrieval-before-execution: if no execution
        # occurred, knowledge=False is not proof that retrieval failed. Report actual
        # routing separately without changing any pass/fail criterion.
        actual_progress={'monitoring_delegations':sum(a['action']=='delegate_monitoring' for a in actions),'knowledge_delegations':sum(a['action']=='delegate_knowledge' for a in actions),'applicable_retrieval_observed':raw_retrieval,'workorder_delegations':sum(a['action']=='delegate_workorder' for a in actions),'approval_requests':sum(a['action']=='request_approval' for a in actions)}
        rows.append({'task_id':r['task_id'],'mechanism':plan['cases'][i-1]['private']['normal_primary']['mechanism'] if 'mechanism' in plan['cases'][i-1]['private']['normal_primary'] else r['group'],'program_success':r['success'],'semantic_knowledge_use':judgment,'primary_success':passed,'lifecycle':r['lifecycle'],'phases':r['phases'],'first_missing_phase':r['first_missing_phase'],'failed_checks':r['failed_checks'],'error':r['error'],'provider_failures':r['provider_failures'],'illegal_proposals':r['illegal_proposals'],'action_rejections':len(rejections),'rejection_reasons':[e.get('reason',e.get('error')) for e in rejections],'last_actions':actions[-3:],'actual_routing_progress':actual_progress,'expert_response_outcomes':expert_responses,'expert_output_truncations':sum(e['finish_reason']=='length' for e in expert_responses),'coordinator_requests':len(responses),'coordinator_tokens':local_tokens,'run_budget':r['budget'],'raw_sha256':r['raw_sha256'],'first_trace_time':raw['trace'][0].get('at'),'last_trace_time':raw['trace'][-1].get('at')})
    by_mechanism={}
    for r in rows:
        d=by_mechanism.setdefault(r['mechanism'],{'n':0,'program_success':0,'primary_success':0});d['n']+=1;d['program_success']+=r['program_success'];d['primary_success']+=r['primary_success']
    teacher=accounting(BASE/'teacher3');base=accounting(operation);paused=accounting(BASE/'base9');budget_study=read(BASE/'expert_budget_comparison/receipt_source_audit.json')
    reviews.extend([BASE/'prompt_semantic_review',BASE/'expert_budget_comparison/deepseek_review',BASE/'expert_budget_comparison/deepseek_review_v2'])
    p=BASE/'teacher3/deepseek_exact_review'
    if p.exists():reviews.append(p)
    review_accounting=[accounting(p) for p in reviews]
    assert teacher['requests']<=360 and base['requests']+paused['requests']<=1080 and sum(r['requests'] for r in review_accounting)<=450
    card=read(BASE/'final_candidate/data_card.json');admission=read(BASE/'final_candidate/episode_admission.json')
    files={str(p):sha(p) for p in [operation/'plan.json',operation/'summary.json',operation/'OPERATION_CLOSED.json',BASE/'normal_prebase_readiness.json',BASE/'final_candidate/data_card.json',BASE/'final_candidate/evidence_registry.json',BASE/'final_candidate/exact_final_file_readiness.json',BASE/'final_candidate/episode_admission.json',BASE/'teacher3/summary.json',BASE/'prompt_selection.json',BASE/'prompt_semantic_review/semantic_summary.json',operation/'knowledge_review_package/review_plan_NOT_AUTHORIZED.json',BASE/'expert_budget_selection_v2.json',BASE/'base9/user_pause_disposition.json',Path(__file__).resolve()]}
    if source['rows']:files[str(review/'semantic_summary.json')]=sha(review/'semantic_summary.json')
    result={'status':'steps1_7_completed_stopped_before_sft','n':9,'program_success_count':sum(r['program_success'] for r in rows),'primary_success_count':sum(r['primary_success'] for r in rows),'primary_success_rate':sum(r['primary_success'] for r in rows)/9,'expert_output_truncations':sum(r['expert_output_truncations'] for r in rows),'diagnostic_phase_caveat':'knowledge phase includes retrieval-before-execution; a missing control execution can make this false despite applicable retrieval. Actual routing progress is separately reported; original criteria unchanged.','by_mechanism':by_mechanism,'first_missing_phase_counts':dict(collections.Counter(r['first_missing_phase'] for r in rows if not r['program_success'])),'results':rows,'teacher_collection':teacher,'baseline_experts':base,'prior_interrupted_baseline_experts':paused,'expert_budget_development_requests':budget_study,'expert_budget_selection':read(BASE/'expert_budget_selection_v2.json'),'deepseek_reviews':review_accounting,'training_data':card,'episode_admission':admission,'model_weights_unchanged':True,'model_structure_or_size_changed':False,'expert_model_unchanged':True,'expert_output_cap_changed_from8192_to16384':True,'prompt_selected':'chinese','state_values_and_action_schema_preserved':True,'project_handbook_lane_disclosed':True,'safety_boundaries_preserved':True,'guard_fact_clause_software_revision':True,'old_dev42_still_paused':True,'sft_started':False,'grpo_started':False,'test_started':False,'limits':['One synthetic device, three training-shared mechanisms; nine episodes are not nine independent mechanisms.','Fixed original-base first attempts only; quality failures remain in the denominator, no reruns.','Prompt diagnostic confirmation uses existing train states and is not complete-episode performance.','Reference reachability is not model demonstration.','No unseen-mechanism or physical-equipment generalization claim.'],'files':files,'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()}
    write(BASE/'stage7_final_report.json',result)
    write(BASE/'STAGE7_STOP.json',{'status':result['status'],'time':time.time(),'report_sha256':sha(BASE/'stage7_final_report.json'),'no_automatic_training_continuation':True})
    print({k:result[k] for k in ['status','n','program_success_count','primary_success_count','primary_success_rate']})
if __name__=='__main__':main()
