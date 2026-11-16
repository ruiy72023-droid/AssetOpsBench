"""Once-only successor collection, after all original batches have closed."""
import argparse
import copy
import json
from pathlib import Path
import sqlite3
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_glm_accounting_only_20261114 as pilot
import prepare_three_case_revision_20261116 as prepared
import run_expansion_campaign_20261116 as campaign
import run_v21_remaining4_review_20261115 as reviewer
import expansion_batch_review_20261116 as admission
import durable_collection_io_20261116 as durable
import source_review_successor_20261116 as source

ROOT=Path(__file__).resolve().parents[2]
PARENT=prepared.PARENT
campaign.OUT=PARENT
OUT=PARENT.parent/'three_case_collection'
ID='three_case_revision_collection_20261116'
GRANT=PARENT/'explicit_user_egress_grant.json'
read=prepared.read;sha=prepared.sha;write=prepared.write


def prerequisites():
    prepared.check()
    original=read(PARENT/'manifest.json')
    for p,h in original['files'].items():assert sha(p)==h,p
    paths=[PARENT/'quota_retry_diversity27']+[PARENT/'continuation_after_quota'/('batch_%02d'%n) for n in [5,6,7]]
    for directory in paths:
        c=read(directory/'review_and_coverage_closed.json')
        assert c['source_review_complete'] and c['eligible_rows_sha256']==sha(directory/'eligible_new_rows.jsonl')
    assert pilot.source_hashes()==read(prepared.OUT/'diversity_train_09/plan_NOT_ACTIVATED.json')['source_sha256']
    # The revised collector must really import the repaired runtime, rather
    # than resolving an old package through the original checkout.
    import industrial_agent.runtime as runtime
    import industrial_agent.workorder_delegation as delegation
    assert Path(runtime.__file__).resolve().is_relative_to(ROOT)
    assert Path(delegation.__file__).resolve().is_relative_to(ROOT)
    return paths


def prepare():
    paths=prerequisites()
    assert not OUT.exists();OUT.mkdir()
    actual=read(GRANT)
    assert actual['approved'] and time.time()<actual['expires_unix']
    reply='智谱额度恢复了，请按照这个顺序执行下去。'
    write(OUT/'revision_egress_amendment.json',{'approved':True,'parent_grant_sha256':sha(GRANT),
        'actual_user_reply':reply,'reference':'Current user repeats ordered plan including 三项修订后补采各执行一次及DeepSeek独立审阅, then instructs execution',
        'task_ids':prepared.TASKS,'teacher_endpoint':actual['endpoint'],'models':actual['models'],
        'review_endpoint':actual['review_approved']['endpoint'],'review_model':actual['review_approved']['model'],
        'expires_unix':actual['expires_unix'],'new_runtime_revision_explicitly_requested':True,
        'once_only_rule_amended_only_for_named_three':True,'max_teacher_calls':360,'automatic_retry':False})
    write(OUT/'fee_policy.json',{'schema':'current_operation_accounting_only_v1','operation_id':ID,
        'operation_root':str(OUT),'task_ids':prepared.TASKS,'user_authorized':True,'authorization_scope':'existing fee preference plus exact named successor collection instruction'})
    files={str(prepared.OUT/'manifest.json'):sha(prepared.OUT/'manifest.json')}
    files.update(read(prepared.OUT/'manifest.json')['files'])
    for p in [Path(__file__).resolve(),Path(source.__file__).resolve(),OUT/'revision_egress_amendment.json',OUT/'fee_policy.json',GRANT]:files[str(p)]=sha(p)
    for directory in paths:files[str(directory/'review_and_coverage_closed.json')]=sha(directory/'review_and_coverage_closed.json')
    cases=[]
    for task in prepared.TASKS:
        directory=OUT/task;directory.mkdir()
        draft=read(prepared.OUT/task/'plan_NOT_ACTIVATED.json')
        plan=copy.deepcopy(draft)
        plan.update(operator_stop_path=str(OUT/'STOP_REQUESTED.json'),authorization=reply+'; explicit ordered three-case successor collection')
        assert not (Path('/opt/industrial-runtime/runs')/plan['run_id']).exists()
        write(directory/'plan.json',plan)
        cfg=read(PARENT/'batch_04'/task/'pilot_control.json')
        cfg.update(operation_plan=str(directory/'plan.json'),operation_fee_waiver={'path':str(OUT/'fee_policy.json'),'sha256':sha(OUT/'fee_policy.json')})
        write(directory/'pilot_control.json',cfg)
        write(directory/'authorization.json',{'user_authorized':True,'plan_sha256':pilot.sha(plan),
            'expires_unix':actual['expires_unix'],'instruction_reference':reply,
            'file_sha256':{str(p):sha(p) for p in [directory/'plan.json',directory/'pilot_control.json',OUT/'fee_policy.json']}})
        for p in [directory/'plan.json',directory/'pilot_control.json',directory/'authorization.json']:files[str(p)]=sha(p)
        cases.append({'task_id':task,'directory':str(directory),'plan_sha256':sha(directory/'plan.json')})
    write(OUT/'manifest.json',{'operation_id':ID,'cases':cases,'files':files,'same_revised_runtime_for_all_three':True,'old_attempts_preserved':True})
    return {'cases':3,'requests_sent':0}


def check():
    prerequisites()
    manifest=read(OUT/'manifest.json')
    for p,h in manifest['files'].items():assert sha(p)==h,p
    assert not (OUT/'STOP_REQUESTED.json').exists()
    assert time.time()<read(OUT/'revision_egress_amendment.json')['expires_unix']
    return manifest


def teacher():
    m=check();assert not (OUT/'execution_started.json').exists()
    writer=durable.DurableWriter(OUT,Path('/opt/industrial-runtime/durable-api-spool/three_case_revision_20261116'))
    old=pilot.write;pilot.write=writer;results=[]
    from industrial_agent.benchmark import read_run,score_run
    from industrial_agent.environment.boundary_interventions import audit_boundary_trace
    from run_v21_remaining4_20261115 import classify
    try:
        writer(OUT/'execution_started.json',{'time':time.time(),'automatic_retry':False})
        for entry in m['cases']:
            check();directory=Path(entry['directory']);plan=read(directory/'plan.json')
            summary=pilot.execute(directory);bundle=read_run(plan['run_id']);score=score_run(bundle,plan['private'])
            boundary=plan['private'].get('synthetic_boundary_after_approval')
            if boundary:
                score['checks']['post_boundary_actions']=audit_boundary_trace(bundle['trace'],boundary['kind'])['passed']
                score['success']=all(score['checks'].values())
            result={'task_id':entry['task_id'],**classify(summary,score)}
            writer(directory/'verdict.json',result);results.append(result)
            print(json.dumps({'task_id':entry['task_id'],'classification':result['classification']},ensure_ascii=False),flush=True)
            if result['stop_reasons']:break
    finally:
        writer(OUT/'report.json',{'operation_id':ID,'results':results,'not_executed':[e['task_id'] for e in m['cases'] if e['task_id'] not in {r['task_id'] for r in results}],'automatic_retry':False,'data_accepted':False})
        pilot.write=old
    return {'attempted':len(results),'data_accepted':False}


def configure_review():
    source.configure(OUT,ID,prepared.TASKS)
    reviewer.ID=ID+'_deepseek_review';reviewer.SOURCE=source.OUT/'review_plan_NOT_AUTHORIZED.json'
    return OUT/'deepseek_exact_review'


def prepare_review():
    m=check();report=read(OUT/'report.json')
    assert not report['not_executed'] and not any(r['stop_reasons'] for r in report['results'])
    out=configure_review()
    write(OUT/'source_manifest.json',m)
    write(OUT/'OPERATION_CLOSED.json',{'teacher_execution_closed':True,'automatic_retry':False,'time':time.time()})
    source.prepare()
    if not read(reviewer.SOURCE)['cases']:return {'review_calls':0}
    result=reviewer.prepare(out)
    actual=read(OUT/'revision_egress_amendment.json');grant=read(out/'approval_template_NOT_AUTHORIZED.json')
    grant.update(approved=True,expires_unix=actual['expires_unix'],user_instruction_reference=actual['reference']+': '+actual['actual_user_reply'])
    write(out/'explicit_review_grant.json',grant)
    return result


def review():
    check();out=configure_review()
    if not read(reviewer.SOURCE)['cases']:return {'review_calls':0}
    assert not (out/'execution_started.json').exists()
    old=reviewer.write;reviewer.write=durable.DurableWriter(OUT,Path('/opt/industrial-runtime/durable-api-spool/three_case_revision_review_20261116'))
    try:return reviewer.execute(out,out/'explicit_review_grant.json')
    finally:reviewer.write=old


def close():
    check();out=configure_review();plan=read(reviewer.SOURCE)
    for p,h in plan['source_files'].items():assert sha(p)==h,p
    if plan['cases']:
        for p,h in read(out/'manifest.json')['files'].items():assert sha(p)==h,p
        report=read(out/'report.json');assert report['stop'] is None and len(report['results'])==len(plan['cases'])
        # Both modules reference the same reviewer adapter in this interpreter.
        assert admission.reviewer is reviewer
        decisions=admission.episode_decisions(plan,report['results']);receipts=admission.audit_review_receipts(out,report)
    else:decisions=admission.episode_decisions(plan,[]);receipts=[]
    raw=(source.OUT/'train_candidate_not_admitted.jsonl').read_bytes().splitlines(keepends=True)
    allowed={i for d in decisions if d['eligible_for_final_archive'] for i in d['rows_0based']}
    with (OUT/'eligible_new_rows.jsonl').open('xb') as f:f.write(b''.join(raw[i] for i in sorted(allowed)))
    write(OUT/'episode_review_dispositions.json',{'episodes':decisions,'held':plan['held_episodes'],'source_adjudication_overrides':[]})
    result={'source_review_complete':True,'eligible_new_rows':len(allowed),'eligible_new_episodes':sum(d['eligible_for_final_archive'] for d in decisions),
        'eligible_rows_sha256':sha(OUT/'eligible_new_rows.jsonl'),'review_source_plan_sha256':sha(reviewer.SOURCE),
        'episode_dispositions':decisions,'review_receipt_crosschecks':receipts,'review_actual_tokens':sum(r['actual_tokens'] for r in receipts),
        'teacher_actual_usage':{r['task_id']:r['summary']['budget'] for r in read(OUT/'report.json')['results']},
        'whole_episode_holds':plan['held_episodes'],'next_batch_decision':'reconcile coverage and freeze final candidate; do not replay failures','formal_sft_accepted':False}
    write(OUT/'review_and_coverage_closed.json',result)
    return {'eligible_new_rows':len(allowed),'eligible_new_episodes':result['eligible_new_episodes']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','teacher','prepare-review','review','close']);a=p.parse_args()
    print(json.dumps({'prepare':prepare,'teacher':teacher,'prepare-review':prepare_review,'review':review,'close':close}[a.mode](),ensure_ascii=False),flush=True)
