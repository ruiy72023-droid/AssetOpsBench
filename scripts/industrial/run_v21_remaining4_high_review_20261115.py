"""Exact-body DeepSeek review adapter; prepare locally, send only after new grant."""
import argparse
import base64
import fcntl
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_v21_remaining4_20261115 as teacher
import operation_fee_waiver_20261114 as accounting
from industrial_agent.api_config import endpoint_for_model
from industrial_agent.deepseek_transport import post
from industrial_agent.provider import credential,read_usage
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import validate

OP=teacher.OP/'deepseek_high_exact_review'
SOURCE=teacher.OP/'post_batch_local_review_high/review_plan_NOT_AUTHORIZED.json'
ID='v21_remaining4_deepseek_high_review_20261115'
ENDPOINT='https://api.deepseek.com/chat/completions'
read=teacher.read
sha=teacher.sha
write=teacher.pilot.write


def check(out):
    manifest=read(out/'manifest.json')
    if manifest['operation_id']!=ID:teacher.blocked('wrong review operation')
    for p,h in manifest['files'].items():
        if sha(p)!=h:teacher.blocked('review frozen input changed: '+p)
    if (out/'OPERATION_CLOSED.json').exists() or (out/'STOP_REQUESTED.json').exists():teacher.blocked('review closed or stopped')
    return read(out/'plan.json')


def grant_check(out,path):
    plan=check(out)
    if not path.is_file():teacher.blocked('exact new DeepSeek approval missing')
    grant=read(path)
    expected={'schema':'v21_remaining4_deepseek_high_grant_v1','approved':True,'operation_id':ID,
        'manifest_sha256':sha(out/'manifest.json'),'endpoint':ENDPOINT,'model':'deepseek-flash',
        'calls':len(plan['cases']),'data_sha256':plan['data_sha256']}
    if any(grant.get(k)!=v for k,v in expected.items()) or not grant.get('user_instruction_reference') or not isinstance(grant.get('expires_unix'),(int,float)) or time.time()>=grant['expires_unix']:
        teacher.blocked('DeepSeek grant does not bind exact prepared bodies')
    return plan


def prepare(out):
    assert not out.exists()
    source=read(SOURCE)
    assert source['cases'] and source['requests_sent']==0 and source['egress_authorized'] is False
    for p,h in source['source_files'].items():assert sha(p)==h,p
    out.mkdir()
    fee={'schema':'current_operation_accounting_only_v1','operation_id':ID,'operation_root':str(out),
        'task_ids':[e['task_id'] for e in source['episodes']],'user_authorized':True,
        'authorization_scope':'fee preference only; exact new DeepSeek grant separately required',
        'usage_policy':'actual usage monitored; no rigid financial limits; only fixed prepared bodies once'}
    write(out/'fee_policy.json',fee)
    data=SOURCE.parent/'train_candidate_not_admitted.jsonl'
    plan={'schema':'v21_remaining4_deepseek_execution_v1','data':str(data),'data_sha256':sha(data),
        'cases':source['cases'],'calibrations_reused':source['calibrations_reused'],
        'rows':source['rows'],'episodes':source['episodes'],'automatic_retry':False,'accepted_for_training':False}
    write(out/'plan.json',plan)
    cfg=read(teacher.CONTROL);cfg.pop('recovered_scope_policy',None)
    cfg.update(paid_api_enabled=True,allowed_models=['deepseek-flash'],max_input_bytes=128000,max_inflight=1,
        complete_task_envelope_required=False,operation_plan=str(out/'plan.json'),
        operation_fee_waiver={'path':str(out/'fee_policy.json'),'sha256':sha(out/'fee_policy.json')})
    write(out/'review_control.json',cfg)
    frozen=dict(source['source_files']);frozen[str(SOURCE)]=sha(SOURCE)
    for calibration in source['calibrations_reused']:frozen.update(calibration['sources'])
    for p in [Path(__file__).resolve(),ROOT/'src/industrial_agent/deepseek_transport.py',ROOT/'src/industrial_agent/api_config.py',ROOT/'scripts/industrial/operation_fee_waiver_20261114.py']:
        frozen[str(p)]=sha(p)
    frozen.update({str(p):sha(p) for p in out.iterdir() if p.is_file()})
    write(out/'manifest.json',{'operation_id':ID,'files':frozen,'endpoint':ENDPOINT,
        'model':'deepseek-flash','calls':len(plan['cases']),'rows':source['rows'],'new_api_calls':0})
    write(out/'approval_template_NOT_AUTHORIZED.json',{'schema':'v21_remaining4_deepseek_high_grant_v1',
        'approved':False,'operation_id':ID,'manifest_sha256':sha(out/'manifest.json'),
        'endpoint':ENDPOINT,'model':'deepseek-flash','calls':len(plan['cases']),
        'data_sha256':plan['data_sha256'],'expires_unix':None,'user_instruction_reference':None})
    return {'rows':source['rows'],'calls':len(plan['cases']),'manifest_sha256':sha(out/'manifest.json'),'new_api_calls':0}


def execute(out,path):
    plan=grant_check(out,path)
    import httpx
    with (out/'review.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        write(out/'execution_started.json',{'operation_id':ID,'grant_sha256':sha(path),'time':time.time()})
        cfg=read(out/'review_control.json');results=[];stop=None
        try:
            for case in plan['cases']:
                grant_check(out,path)
                body=case['body'];assert value_sha(body)==case['body_sha256']
                # The generic accounting lane binds each exact case/body to the
                # immutable plan, rejects duplicate attempts and preserves usage.
                reservation=accounting.reserve(cfg,'deepseek-flash',case['input_bytes'],8192,body['messages'],body,
                    purpose='source_bound_semantic_review_20261114',request_scope=str(out/'review.api.jsonl'),
                    probe={'plan_sha256':value_sha(plan),'case_id':case['case_id']})
                with (out/'review.api.jsonl').open('a') as f:
                    f.write(json.dumps({'kind':'request','case_id':case['case_id'],'body_sha256':case['body_sha256'],'reservation_id':reservation['id']})+'\n')
                    f.flush()
                usage=None;status=None;failure=None;judgment=None;financial_error=None
                try:
                    assert endpoint_for_model('deepseek-flash')==ENDPOINT
                    with httpx.Client(timeout=300,trust_env=False,transport=httpx.HTTPTransport(retries=0),follow_redirects=False) as client:
                        response=post(client,ENDPOINT,credential('deepseek-flash'),body,300)
                    status=response.status_code;data=response.json();usage=read_usage(data) if status==200 else None
                    write(out/(reservation['id']+'_response.json'),{'case_id':case['case_id'],'http_status':status,
                        'data':data,'raw_response_b64':base64.b64encode(response.content).decode(),'raw_response_sha256':hashlib.sha256(response.content).hexdigest(),'body_sha256':case['body_sha256']})
                    if status!=200 or usage is None or data.get('model')!='deepseek-flash' or usage['completion_tokens']>8192:
                        financial_error='http_identity_usage_or_cap';raise ValueError(financial_error)
                    choice=data['choices'][0]
                    if choice['finish_reason']!='stop':raise ValueError('review_incomplete_'+str(choice['finish_reason']))
                    judgment=validate(choice['message'],case['rows'])
                except Exception as error:
                    failure={'kind':type(error).__name__,'message':str(error)[:200]}
                    if usage is None:financial_error=financial_error or 'unknown_usage'
                finally:
                    settled=accounting.settle(reservation,usage,status,failure_reason=financial_error)
                calibrated=not case['expected_calibration'] or judgment is not None and judgment['rows'][0]['verdict']==case['expected_calibration']
                result={'case_id':case['case_id'],'rows':case['rows'],'judgment':judgment,'error':failure,
                    'transport_and_format_passed':failure is None,'calibration_passed':calibrated,
                    'reservation_id':reservation['id'],'usage':usage,'settlement_halt':settled.get('halt_reason'),'data_accepted':False}
                write(out/(case['case_id']+'.json'),result);results.append(result)
                if failure or not calibrated or settled.get('halt_reason'):stop=case['case_id'];break
        except Exception as error:
            stop={'kind':type(error).__name__,'message':str(error)[:200]}
            raise
        finally:
            write(out/'report.json',{'operation_id':ID,'results':results,'stop':stop,'accepted_for_training':False,'automatic_retry':False})
            write(out/'OPERATION_CLOSED.json',{'operation_id':ID,'automatic_continuation':False,'time':time.time()})
        return {'cases_completed':len(results),'stop':stop,'accepted_for_training':False}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','check','execute']);p.add_argument('--grant',type=Path)
    a=p.parse_args()
    if a.mode=='prepare':result=prepare(OP)
    elif a.mode=='check':result={'cases':len(check(OP)['cases']),'new_api_calls':0}
    else:
        if a.grant is None:p.error('execute requires the new exact DeepSeek grant')
        result=execute(OP,a.grant.resolve())
    print(json.dumps(result,ensure_ascii=False))
