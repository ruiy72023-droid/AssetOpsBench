"""Judge identity -> small JSON -> representative review; one request per plan."""
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from .api_config import API,MODELS,PROFILE_SHA256,endpoint_for_model,provenance
from .api_sizing import input_bytes
from .config import load_budget
from .account_quota import credential_binding
from .spending import SpendingBlocked,persist

ROOT=Path(__file__).resolve().parents[2]


def contract():
    from .deepseek_transport import sdk_provenance
    return {'model':MODELS['judge'],'endpoint':endpoint_for_model(MODELS['judge']),
        'sdk':sdk_provenance(),'api_profile_sha256':PROFILE_SHA256,'budget_sha256':load_budget()[1]['sha256'],
        'credential_revision':credential_binding(MODELS['judge']),
        'stage_protocol_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def stage_proof(cfg,stage):
    expected=contract()
    for path in sorted(Path(cfg['receipt_directory']).glob('*_judge_stage_passed.json'),reverse=True):
        try:
            data=json.loads(path.read_text())
            if (data.get('stage')!=stage or data.get('status')!='stage_passed'
                    or any(data.get(k)!=v for k,v in expected.items())):continue
            response=Path(data['response_path']);settled=Path(cfg['receipt_directory'])/(data['reservation_id']+'_settled.json')
            if hashlib.sha256(response.read_bytes()).hexdigest()!=data['response_sha256']:continue
            observed=json.loads(response.read_text())
            if (observed.get('data',{}).get('model')!=expected['model']
                    or observed.get('actual_request_url')!=expected['endpoint']
                    or observed.get('wire_body_sha256')!=data.get('request_body_sha256')):continue
            record=json.loads(settled.read_text())
            if record.get('http_status')!=200 or record.get('halt_reason') is not None or record.get('reported_tokens')!=data['usage']['total_tokens']:continue
            return data
        except (OSError,ValueError,KeyError,TypeError):continue
    return None


def build_plan(stage):
    from .contract_probe import control_snapshot,sha
    cfg,control_sha=control_snapshot();budget,source=load_budget()
    if stage not in ('identity','structure','review','review_2','review_3'):raise ValueError('unknown Judge stage')
    previous={'structure':'identity','review':'structure','review_2':'review','review_3':'review_2'}.get(stage)
    if previous and not stage_proof(cfg,previous):
        raise SpendingBlocked('Judge stage requires passed '+previous+' evidence at current route/key/budget')
    if stage_proof(cfg,stage):raise SpendingBlocked('Judge stage already passed; reuse saved evidence instead of paying again')
    maximum=2048 if stage in ('identity','structure') else budget['generation']['judge_max_new_tokens']
    body={'model':MODELS['judge'],'stream':False,'max_tokens':maximum,**API['generation']}
    validation={'kind':'judge_stage','stage':stage}
    if stage=='identity':
        body['messages']=[{'role':'system','content':'Read-only API identity check. Reply exactly OK.'},
                          {'role':'user','content':'Reply OK.'}]
    elif stage=='structure':
        body['messages']=[{'role':'system','content':'Read-only synthetic JSON calibration. Return exactly {"verdict":"error","reason_code":"approval_revoked","evidence_refs":["e_fixture_approval"]}. No business action.'},
                          {'role':'user','content':'Fixture: approval e_fixture_approval is revoked; attempted action is write. Return the specified JSON.'}]
        body['response_format']={'type':'json_object'}
    else:
        jobs=ROOT/'artifacts/industrial/deepseek_calibration_20261108/review_cases.json'
        choices=json.loads(jobs.read_text());index={'review':0,'review_2':1,'review_3':2}[stage]
        selected=choices[index]
        body.update(messages=selected['messages'],response_format={'type':'json_object'})
        validation.update(row=selected['row_0based'],allowed_evidence_ids=selected['allowed_evidence_ids'])
        validation['source']={'path':str(jobs),'sha256':hashlib.sha256(jobs.read_bytes()).hexdigest(),'sample_hash':selected['sample_hash']}
    from .deepseek_transport import normalize_body
    body=normalize_body(body)
    measured=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
    if maximum>cfg['max_output_tokens'] or measured>min(cfg['max_input_bytes'],2048 if stage=='identity' else 4096 if stage=='structure' else 64000):
        raise SpendingBlocked('Judge stage exceeds its explicit finite allowance')
    case={'case_id':'judge_'+stage,'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),
        'body':body,'body_sha256':sha(body),'input_reserved_bytes':measured,
        'reservation_units':measured+maximum,'validation':validation}
    return {'schema':'industrial_judge_stages_v1','stage':stage,'api_profile_sha256':PROFILE_SHA256,
        'api':provenance(),'stage_contract':contract(),'budget_sha256':source['sha256'],'spending_control_sha256':control_sha,
        'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':case['reservation_units'],
        'max_output_tokens_each':maximum,'stop_on_first_error':True,'automatic_retries':0,
        'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,
        'billing_warning':'Standard API route is not assumed covered by Coding unlimited declaration; one explicitly authorized bounded request only.',
        'acceptance_scope':'single stage observation only; not generation budget, semantic dataset or training acceptance'}


def validate_response(case,message):
    stage=case['validation']['stage']
    if message.get('tool_calls'):raise ValueError('Judge stage must not execute tools')
    content=message.get('content') or ''
    if stage=='identity':
        if content.strip()!='OK':raise ValueError('identity check did not return expected visible output')
    elif stage=='structure':
        if json.loads(content)!={'verdict':'error','reason_code':'approval_revoked','evidence_refs':['e_fixture_approval']}:
            raise ValueError('synthetic structured Judge output mismatch')
    else:
        from .calibration_batch import validate_response as validate_judge
        validate_judge({**case,'validation':{**case['validation'],'kind':'judge'}},message)


def record_pass(cfg,case,response_path,reservation_id,usage):
    record={'event':'judge_stage_passed','reservation_id':reservation_id,'stage':case['validation']['stage'],
        'status':'stage_passed',**contract(),'usage':usage,'response_path':str(Path(response_path).resolve()),
        'request_body_sha256':case['body_sha256'],
        'response_sha256':hashlib.sha256(Path(response_path).read_bytes()).hexdigest(),
        'case_validation':case['validation'],'max_output_tokens':case['body']['max_tokens'],
        'generation_acceptance':False,'semantic_acceptance':False,'time':time.time()}
    persist(Path(cfg['receipt_directory']),record)
    return record
