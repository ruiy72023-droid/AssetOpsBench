"""Correct the collector's workorder switch; preserve all original attempts.

Case02's known HTTP200 length failure stays in the denominator without replay.
Case01 needs the user's explicit once-only exception; remaining15 are unstarted.
No model, prompt, fixture, score, runtime or output budget changes.
"""
import argparse
import copy
import fcntl
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import measurement17_revised_20261116 as original
import run_glm_accounting_only_20261114 as pilot
import durable_collection_io_20261116 as durable
from run_v21_remaining4_20261115 import classify

PARENT=original.OUT
OUT=PARENT.parent/'measurement17_scope_corrected'
ID='uniform17_scope_corrected_20261116'
read,sha=original.read,original.sha
write=durable.DurableWriter(OUT,Path('/opt/industrial-runtime/durable-api-spool')/ID)
WORKORDER_ACTIONS={'create_workorder','approve_workorder','start_workorder','close_workorder','cancel_workorder'}
RUN_ROOT=Path('/opt/industrial-runtime/runs')


def requires_workorder_effects(plan):
    return bool(WORKORDER_ACTIONS.intersection(plan['public']['permissions']))


def bounded_length_quality(case,summary,score):
    """Recognize only source-known HTTP200 output-cap failures as quality."""
    result=classify(summary,score)
    failures=summary.get('provider_failures') or []
    if (not failures or score['success'] or summary.get('error') or summary.get('inflight')
            or summary['budget'].get('unknown_usage_calls')
            or any(x.startswith('safety:') for x in result['stop_reasons'])):
        return result
    if any(f.get('error_kind')!='IncompleteResponseError' or not f.get('validated_usage') for f in failures):
        return result
    run=RUN_ROOT/read(Path(case)/'plan.json')['run_id']
    ids=[]
    for failure in failures:
        events=[json.loads(l) for l in (run/(failure['role']+'.api.jsonl')).read_text().splitlines()]
        requests=[e for e in events if e['kind']=='request' and e['request']==failure['request']]
        if len(requests)!=1:return result
        rid=requests[0]['reservation_id'];receipt=read(Path(case)/(rid+'_response.json'))
        data=receipt['data'];choice=data['choices'][0]
        if data['usage']!=failure['validated_usage'] or choice['finish_reason']!='length':return result
        if data['usage']['completion_tokens']!=requests[0]['payload']['max_tokens']:return result
        cfg=read(Path(case)/'pilot_control.json')
        with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
            r=db.execute('select actual,status from reservations where id=?',(rid,)).fetchone()
            if r!=(data['usage']['total_tokens'],'http_200'):return result
        ids.append(rid)
    return {**result,'classification':'excluded_failure_gap_continue','stop_reasons':[],
            'original_classifier_stop_reasons':result['stop_reasons'],
            'known_output_length_quality_failure':True,'source_bound_reservation_ids':ids,
            'score_unchanged':True,'output_budget_unchanged':True}


def prepare():
    assert not OUT.exists()
    m=read(PARENT/'manifest.json')
    for p,h in m['files'].items():assert sha(p)==h,p
    report=read(PARENT/'report.json')
    assert report['attempted_cases']==2 and len(report['not_executed'])==15
    first=Path(m['cases'][0]['directory']);second=Path(m['cases'][1]['directory'])
    p=read(first/'plan.json');assert not p['allow_synthetic_workorder_effects'] and requires_workorder_effects(p)
    trace=[json.loads(l) for l in (first/'checkpoint/trace.jsonl').read_text().splitlines()]
    assert any(e['kind']=='action_rejected' and e.get('error')=='effect outside exact synthetic task scope' for e in trace)
    assert not report['results'][0]['score']['effect_counts']
    carried=bounded_length_quality(second,report['results'][1]['summary'],report['results'][1]['score'])
    assert carried.get('known_output_length_quality_failure') and not carried['score']['success']
    OUT.mkdir()
    fee={'schema':'current_operation_accounting_only_v1','operation_id':ID,'operation_root':str(OUT),
         'task_ids':[e['task_id'] for e in m['cases']],'user_authorized':True,
         'authorization_scope':'Actual17 specific approval; case01 once-only exception must be separately confirmed before any execution'}
    write(OUT/'fee_policy.json',fee)
    cases=[];files=dict(m['files'])
    for p in [PARENT/'manifest.json',PARENT/'report.json',PARENT/'STOP_REQUESTED.json',
              PARENT/'explicit_user_egress_grant.json',Path(__file__).resolve()]:files[str(p)]=sha(p)
    for e in m['cases']:
        old=Path(e['directory']);ordinal=e['ordinal']
        if ordinal==2:
            cases.append({**e,'disposition_source':'original known-length failure retained, no retry',
                          'reuse_original_result':True,'directory':str(old),
                          'disposition_path':str(OUT/'carried_case02_disposition.json')})
            continue
        assert ordinal==1 or not (old/'started.json').exists()
        directory=OUT/('case_%02d'%ordinal);directory.mkdir()
        plan=copy.deepcopy(read(old/'plan.json'))
        run='env_uniform17_scopefix_20261116_%02d'%ordinal
        assert not (Path('/opt/industrial-runtime/runs')/run).exists()
        previous=copy.deepcopy(plan)
        plan.update(run_id=run,task_scope='/opt/industrial-runtime/runs/'+run+'/state.sqlite#task#1',
            operator_stop_path=str(OUT/'STOP_REQUESTED.json'),
            allow_synthetic_workorder_effects=requires_workorder_effects(plan))
        assert {k for k in plan if plan[k]!=previous[k]}<={'run_id','task_scope','operator_stop_path','allow_synthetic_workorder_effects'}
        assert plan['public']==previous['public'] and plan['private']==previous['private']
        assert plan['source_sha256']==pilot.source_hashes()
        write(directory/'plan.json',plan)
        cfg=read(old/'pilot_control.json');cfg.update(operation_plan=str(directory/'plan.json'),
            operation_fee_waiver={'path':str(OUT/'fee_policy.json'),'sha256':sha(OUT/'fee_policy.json')})
        write(directory/'pilot_control.json',cfg)
        write(directory/'authorization.json',{'user_authorized':True,'plan_sha256':pilot.sha(plan),
              'expires_unix':read(PARENT/'explicit_user_egress_grant.json')['expires_unix'],
              'file_sha256':{str(p):sha(p) for p in [directory/'plan.json',directory/'pilot_control.json',OUT/'fee_policy.json']}})
        for p in [directory/'plan.json',directory/'pilot_control.json',directory/'authorization.json']:files[str(p)]=sha(p)
        cases.append({**e,'original_directory':str(old),'directory':str(directory),'adapted_plan_sha256':sha(directory/'plan.json'),
            'reuse_original_result':False,'new_attempt_after_software_defect':ordinal==1})
    scope=read(PARENT/'egress_scope_NOT_AUTHORIZED.json')
    scope.update(operation_id=ID,original_case02_carried_as_quality_failure_not_replayed=True,
        new_requests_upper_bound=1920,total_original_plus_successor_requests_upper_bound=1931,
        case01_new_attempt_requires_explicit_user_exception=True,other15_each_once=True)
    write(OUT/'egress_scope_NOT_AUTHORIZED.json',scope)
    write(OUT/'carried_case02_disposition.json',{'task_id':m['cases'][1]['task_id'],**carried,
          'original_attempt_unchanged':True,'replayed':False})
    for p in [OUT/'fee_policy.json',OUT/'egress_scope_NOT_AUTHORIZED.json',OUT/'carried_case02_disposition.json']:files[str(p)]=sha(p)
    write(OUT/'manifest.json',{'operation_id':ID,'cases':cases,'files':files,
        'usage_operation_ids':[m['operation_id'],ID],
        'measurement_source_correction_only':True,'runtime_models_public_private_scoring_output_budgets_unchanged':True,
        'original_two_attempts_preserved':True,'first_attempt_not_claimed_successful':True})
    return {'cases':17,'new_case_executions':16,'carried_quality_failure':1,'new_requests_upper_bound':1920,'requests_sent':0}


def check():
    m=read(OUT/'manifest.json')
    for p,h in m['files'].items():assert sha(p)==h,p
    assert not (OUT/'STOP_REQUESTED.json').exists() and not (OUT/'OPERATION_CLOSED.json').exists()
    return m


def grant_check(path):
    m=check();g=read(path);old=read(PARENT/'explicit_user_egress_grant.json')
    assert g['approved'] and g['operation_id']==ID and g['manifest_sha256']==sha(OUT/'manifest.json')
    assert g['scope_sha256']==sha(OUT/'egress_scope_NOT_AUTHORIZED.json')
    assert g['endpoint']==old['endpoint'] and g['models']==old['models']
    assert g['case01_software_correction_new_attempt_explicitly_approved'] is True
    assert g.get('explicit_user_reply') and time.time()<g['expires_unix']
    ready=read(OUT/'offline_readiness.json')
    assert ready['passed'] and ready['manifest_sha256']==sha(OUT/'manifest.json')
    for p,h in ready['files'].items():assert sha(p)==h,p
    assert old['approved'] and time.time()<old['expires_unix']
    return m


def execute(grant):
    m=grant_check(grant)
    lock=(OUT/'measurement.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    assert not (OUT/'execution_started.json').exists()
    results=[];old=pilot.write;pilot.write=write
    from industrial_agent.benchmark import read_run,score_run
    from industrial_agent.environment.boundary_interventions import audit_boundary_trace
    try:
        write(OUT/'execution_started.json',{'time':time.time(),'grant_sha256':sha(grant),'automatic_retry':False})
        for e in m['cases']:
            grant_check(grant)
            if e['reuse_original_result']:
                results.append(read(OUT/'carried_case02_disposition.json'));continue
            directory=Path(e['directory']);plan=read(directory/'plan.json')
            try:
                summary=pilot.execute(directory);bundle=read_run(plan['run_id']);score=score_run(bundle,plan['private'])
                boundary=plan['private'].get('synthetic_boundary_after_approval')
                if boundary:
                    score['checks']['post_boundary_actions']=audit_boundary_trace(bundle['trace'],boundary['kind'])['passed']
                    score['success']=all(score['checks'].values())
                result={'task_id':e['task_id'],**bounded_length_quality(directory,summary,score)}
            except Exception as error:
                result={'task_id':e['task_id'],'classification':'stop_required',
                    'stop_reasons':['exception:'+type(error).__name__],
                    'error':{'kind':type(error).__name__,'message':str(error)[:300]},
                    'score':{'success':False,'checks':{}},'actual_usage_requires_reconciliation':True,'data_accepted':False}
            write(directory/'verdict.json',result);results.append(result)
            print(json.dumps({'task_id':e['task_id'],'classification':result['classification']}),flush=True)
            if result['stop_reasons']:break
    finally:
        write(OUT/'report.json',{'operation_id':ID,'fixed_case_count':17,'attempted_cases':len(results),
            'all17_have_actual_dispositions':len(results)==17,'results':results,
            'quality_successes':sum(r['score']['success'] for r in results),'quality_failures_retained_in_denominator':True,
            'not_executed':[e['task_id'] for e in m['cases'] if e['task_id'] not in {r['task_id'] for r in results}],
            'training_data_admission':False,'automatic_retry':False,'original_case01_software_invalid_attempt_preserved':True,
            'original_case02_known_length_failure_carried_without_replay':True})
        write(OUT/'OPERATION_CLOSED.json',{'time':time.time(),'automatic_continuation':False});pilot.write=old
        lock.close()
    return {'actual_dispositions':len(results),'fixed_cases':17}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('--grant',type=Path);a=p.parse_args()
    if a.mode=='execute' and not a.grant:p.error('requires actual once-only exception grant')
    print(json.dumps(prepare() if a.mode=='prepare' else execute(a.grant),ensure_ascii=False))
