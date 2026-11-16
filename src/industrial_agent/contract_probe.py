"""Explicitly authorized fixed smoke requests, isolated from ordinary paid work.

No automatic approval, retry, model validation-list update or purpose acceptance.
Every attempt uses the existing cross-process spending ledger and durable receipts.
"""
import copy
import base64
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

import httpx
from httpx import Client

from .api_config import API,MODELS,CHAT_URL,PROFILE_SHA256,provenance,endpoint_for_model
from .api_calibration import prompt_contract_sha256
from .api_sizing import input_bytes
from .config import load_budget
from .provider import credential,decode,read_usage,OutputLimitExceeded,UsageUnverified,IncompleteResponseError
from .spending import SpendingBlocked,_reserve_controlled,settle,persist


def sha(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def control_snapshot():
    path=Path(os.getenv('INDUSTRIAL_API_SPENDING_CONTROL','/opt/data/private/industrial-persistent/api_spending_control.json'))
    raw=path.read_bytes();cfg=json.loads(raw)
    if cfg.get('paid_api_enabled') is not False:
        raise SpendingBlocked('fixed bootstrap probe requires ordinary paid API to remain paused')
    for key in ('max_calls','batch_token_limit','max_input_bytes','max_output_tokens'):
        if type(cfg.get(key)) is not int or cfg[key]<=0:raise SpendingBlocked('invalid spending control: '+key)
    if cfg.get('max_inflight')!=1:raise SpendingBlocked('probe requires shared serial inflight limit')
    return cfg,hashlib.sha256(raw).hexdigest()


def build_plan():
    cfg,control_sha=control_snapshot()
    cases=[]
    for role in ('experts','teacher','judge'):
        if MODELS[role] not in cfg.get('allowed_models',[]):
            raise SpendingBlocked('probe model outside current project selection')
        body={'model':MODELS[role],'stream':False,'temperature':0,'max_tokens':2048,
            **copy.deepcopy(API['generation']),
            'messages':[{'role':'system','content':'This is a synthetic read-only API interface check. Call synthetic_echo exactly once with value 7. Do not produce prose. No physical or business operation exists.'},
                        {'role':'user','content':'Call synthetic_echo with value 7 now.'}],
            'tools':[{'type':'function','function':{'name':'synthetic_echo','description':'Read-only synthetic echo; no external effects.',
                'parameters':{'type':'object','properties':{'value':{'type':'integer'}},'required':['value'],'additionalProperties':False}}}],
            'tool_choice':'auto'}
        if role=='judge':
            from .deepseek_transport import normalize_body
            body=normalize_body(body)
        measured=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
        if measured>min(cfg['max_input_bytes'],4096) or 2048>cfg['max_output_tokens']:
            raise SpendingBlocked('fixed probe exceeds existing spending limits')
        cases.append({'case_id':'native_echo_'+role,'role':role,'body':body,'body_sha256':sha(body),
                      'endpoint':endpoint_for_model(body['model']),
                      'input_reserved_bytes':measured,'reservation_units':measured+2048})
    total=sum(c['reservation_units'] for c in cases)
    if cfg['max_calls']<3 or cfg['batch_token_limit']<total:
        raise SpendingBlocked('fixed three-request probe cannot fit current project allowance')
    return {'schema':'industrial_fixed_contract_probe_v1','api_profile_sha256':PROFILE_SHA256,
        'api':provenance(),'prompt_contract_sha256':prompt_contract_sha256(),
        'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,
        'endpoint':CHAT_URL,'cases':cases,'max_calls':3,'reservation_limit':total,
        'max_output_tokens_each':2048,'max_requested_output_tokens_all':6144,
        'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'acceptance_scope':'smoke_observation_only; not total-output proof, purpose calibration or task sufficiency',
        'billing_mode':API['billing_mode'],
        'pricing_source':'https://docs.bigmodel.cn/cn/coding-plan/team',
        'estimated_cny_if_contract_honored':None,'estimated_subscription_points':None,
        'price_limitations':'Enterprise Coding Plan usage: actual points and overage depend on account/model coefficients, cached usage and time. Standard API RMB estimate does not apply; no account points or RMB hard cap is asserted.'}


def prepare(directory,*,calibration=False,judge_stage=None,judge_sample=None,finish_review=False,protocol_validation=False,response_calibration=False,finish_sampling=False,reason_v4_sample=False,nonfinish_calibration=False,nonfinish_calibration_v2=False,delegation_handoff_calibration=False,nonfinish_v3_probe=False,nonfinish_v3_remaining=False,nonfinish_v4_probe=False,nonfinish_v4_gap=False,candidate_v4_sampling=False,row1072_16k=False,candidate_remaining3=False,codec_calibration=False,codec_samples=False,selective_v2_calibration=False,selective_v2_row1200=False,approval_focus_calibration=False,approval_focus_row1200=False,approval_focus_v2_calibration=False,approval_focus_v2_row1200=False,delegate_focused_calibration=False,delegate_focused_row1171=False,delegate_v2_calibration=False,delegate_v2_row1171=False,delegate_80k_row984=False,delegate_80k_row873_v2=False,delegate_format_v3=None,delegate_material_v4=None):
    if calibration:raise SpendingBlocked('mixed first batch retired; use identity -> structure -> review Judge stages')
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False)
    if delegate_material_v4:
        from .judge_delegate_material_v4_campaign import build_plan as material_builder
        builder=lambda:material_builder(delegate_material_v4)
    elif delegate_format_v3:
        from .judge_delegate_format_v3_campaign import build_plan as format_builder
        builder=lambda:format_builder(delegate_format_v3)
    elif delegate_80k_row873_v2:
        from .judge_delegate_80k_row873_v2 import build_plan as builder
    elif delegate_80k_row984:
        from .judge_delegate_80k_row984 import build_plan as builder
    elif delegate_v2_calibration or delegate_v2_row1171:
        from .judge_delegate_v2_campaign import build_plan as delegate_v2_builder
        builder=lambda:delegate_v2_builder('calibration' if delegate_v2_calibration else 'row1171')
    elif delegate_focused_calibration or delegate_focused_row1171:
        from .judge_delegate_focused_campaign import build_plan as delegate_builder
        builder=lambda:delegate_builder('calibration' if delegate_focused_calibration else 'row1171')
    elif approval_focus_v2_calibration or approval_focus_v2_row1200:
        from .judge_approval_focus_v2_campaign import build_plan as focus_v2_builder
        builder=lambda:focus_v2_builder('calibration' if approval_focus_v2_calibration else 'row1200')
    elif approval_focus_calibration or approval_focus_row1200:
        from .judge_approval_focus_campaign import build_plan as focus_builder
        builder=lambda:focus_builder('calibration' if approval_focus_calibration else 'row1200')
    elif selective_v2_calibration or selective_v2_row1200:
        from .judge_selective_v2_campaign import build_plan as selective_builder
        builder=lambda:selective_builder('calibration' if selective_v2_calibration else 'row1200')
    elif codec_calibration or codec_samples:
        from .judge_oversized_codec_campaign import build_plan as codec_builder
        builder=lambda:codec_builder('calibration' if codec_calibration else 'samples')
    elif candidate_remaining3:
        from .judge_candidate_remaining3 import build_plan as builder
    elif row1072_16k:
        from .judge_row1072_16k_probe import build_plan as builder
    elif candidate_v4_sampling:
        from .judge_candidate_v4_sampling import build_plan as builder
    elif nonfinish_v4_gap:
        from .judge_nonfinish_v4_gap_probe import build_plan as builder
    elif nonfinish_v4_probe:
        from .judge_nonfinish_v4_probe import build_plan as builder
    elif nonfinish_v3_remaining:
        from .judge_nonfinish_v3_remaining import build_plan as builder
    elif nonfinish_v3_probe:
        from .judge_nonfinish_v3_probe import build_plan as builder
    elif delegation_handoff_calibration:
        from .judge_delegation_handoff_calibration import build_plan as builder
    elif nonfinish_calibration_v2:
        from .judge_nonfinish_calibration_v2 import build_plan as builder
    elif nonfinish_calibration:
        from .judge_nonfinish_calibration import build_plan as builder
    elif reason_v4_sample:
        from .judge_reason_v4_sample import build_plan as builder
    elif finish_sampling:
        from .judge_finish_sampling import build_plan as builder
    elif response_calibration:
        from .judge_response_calibration import build_plan as builder
    elif protocol_validation:
        from .judge_protocol_validation import build_plan as builder
    elif finish_review:
        from .finish_review import build_plan as finish_builder
        builder=finish_builder
    elif judge_sample is not None:
        from .judge_sampling import build_plan as sample_builder
        builder=lambda:sample_builder(judge_sample)
    elif judge_stage:
        from .judge_stages import build_plan as stage_builder
        builder=lambda:stage_builder(judge_stage)
    else:builder=build_plan
    plan=builder();plan['probe_session_id']=uuid.uuid4().hex;plan_sha=sha(plan)
    (directory/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    authorization={'schema':'industrial_fixed_probe_authorization_v1','approved':False,
        'plan_sha256':plan_sha,'max_calls':plan['max_calls'],'reservation_limit':plan['reservation_limit'],
        'approval_reference':'','expires_unix':int(time.time())+86400}
    (directory/'authorization.json').write_text(json.dumps(authorization,ensure_ascii=False,indent=2)+'\n')
    return {'plan_sha256':plan_sha,'max_calls':plan['max_calls'],'reservation_limit':plan['reservation_limit'],
        'estimated_cny_if_contract_honored':plan['estimated_cny_if_contract_honored'],'approved':False,'paid_requests':0}


def reviewed_request(directory,case_id):
    directory=Path(directory)
    plan=json.loads((directory/'plan.json').read_text())
    auth=json.loads((directory/'authorization.json').read_text())
    if (auth.get('schema')!='industrial_fixed_probe_authorization_v1' or auth.get('approved') is not True
            or not isinstance(auth.get('approval_reference'),str) or not auth['approval_reference'].strip()):
        raise SpendingBlocked('explicit finite probe approval is missing; ordinary paid remains paused')
    if auth.get('terminal_result'):
        raise SpendingBlocked('fixed probe already terminated; reconcile before any newly authorized attempt')
    if type(auth.get('expires_unix')) is not int or time.time()>=auth['expires_unix']:
        raise SpendingBlocked('probe approval expired')
    core={k:v for k,v in plan.items() if k!='probe_session_id'}
    session=plan.get('probe_session_id')
    if plan.get('schema')=='industrial_first_calibration_batch_v1':
        raise SpendingBlocked('mixed first batch retired; no paid replay')
    if plan.get('schema') in ('industrial_judge_delegate_material_v4_calibration','industrial_judge_delegate_material_v4_sample'):
        from .judge_delegate_material_v4_campaign import build_plan as material_builder
        builder=lambda:material_builder('calibration' if plan['schema'].endswith('calibration') else 'sample')
    elif plan.get('schema') in ('industrial_judge_delegate_format_v3_calibration','industrial_judge_delegate_format_v3_sample'):
        from .judge_delegate_format_v3_campaign import build_plan as format_builder
        builder=lambda:format_builder('calibration' if plan['schema'].endswith('calibration') else 'sample')
    elif plan.get('schema')=='industrial_judge_delegate_80k_row873_v2':
        from .judge_delegate_80k_row873_v2 import build_plan as builder
    elif plan.get('schema')=='industrial_judge_delegate_80k_row984':
        from .judge_delegate_80k_row984 import build_plan as builder
    elif plan.get('schema') in ('industrial_judge_delegate_v2_calibration','industrial_judge_delegate_v2_row1171'):
        from .judge_delegate_v2_campaign import build_plan as delegate_v2_builder
        builder=lambda:delegate_v2_builder('calibration' if plan['schema'].endswith('calibration') else 'row1171')
    elif plan.get('schema') in ('industrial_judge_delegate_focused_calibration','industrial_judge_delegate_focused_row1171'):
        from .judge_delegate_focused_campaign import build_plan as delegate_builder
        builder=lambda:delegate_builder('calibration' if plan['schema'].endswith('calibration') else 'row1171')
    elif plan.get('schema') in ('industrial_judge_approval_focus_v2_calibration','industrial_judge_approval_focus_v2_row1200'):
        from .judge_approval_focus_v2_campaign import build_plan as focus_v2_builder
        builder=lambda:focus_v2_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
    elif plan.get('schema') in ('industrial_judge_approval_focus_calibration','industrial_judge_approval_focus_row1200'):
        from .judge_approval_focus_campaign import build_plan as focus_builder
        builder=lambda:focus_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
    elif plan.get('schema') in ('industrial_judge_selective_v2_calibration','industrial_judge_selective_v2_row1200'):
        from .judge_selective_v2_campaign import build_plan as selective_builder
        builder=lambda:selective_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
    elif plan.get('schema') in ('industrial_judge_codec_calibration','industrial_judge_codec_samples'):
        from .judge_oversized_codec_campaign import build_plan as codec_builder
        builder=lambda:codec_builder('calibration' if plan['schema'].endswith('calibration') else 'samples')
    elif plan.get('schema')=='industrial_judge_candidate_remaining3':
        from .judge_candidate_remaining3 import build_plan as builder
    elif plan.get('schema')=='industrial_judge_row1072_16k_probe':
        from .judge_row1072_16k_probe import build_plan as builder
    elif plan.get('schema')=='industrial_judge_candidate_v4_sampling':
        from .judge_candidate_v4_sampling import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_v4_gap_probe':
        from .judge_nonfinish_v4_gap_probe import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_v4_single_probe':
        from .judge_nonfinish_v4_probe import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_v3_remaining':
        from .judge_nonfinish_v3_remaining import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_v3_single_probe':
        from .judge_nonfinish_v3_probe import build_plan as builder
    elif plan.get('schema')=='industrial_judge_delegation_handoff_calibration_v1':
        from .judge_delegation_handoff_calibration import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_calibration_v2':
        from .judge_nonfinish_calibration_v2 import build_plan as builder
    elif plan.get('schema')=='industrial_judge_nonfinish_calibration_v1':
        from .judge_nonfinish_calibration import build_plan as builder
    elif plan.get('schema')=='industrial_judge_reason_v4_sample':
        from .judge_reason_v4_sample import build_plan as builder
    elif plan.get('schema')=='industrial_judge_finish_sampling_v3':
        from .judge_finish_sampling import build_plan as builder
    elif plan.get('schema')=='industrial_judge_response_calibration_v3':
        from .judge_response_calibration import build_plan as builder
    elif plan.get('schema')=='industrial_judge_protocol_validation_v2':
        from .judge_protocol_validation import build_plan as builder
    elif plan.get('schema')=='industrial_finish_review_v1':
        from .finish_review import build_plan as finish_builder
        builder=finish_builder
    elif plan.get('schema')=='industrial_judge_sample_v1':
        from .judge_sampling import build_plan as sample_builder
        builder=lambda:sample_builder(plan['sample_index'])
    elif plan.get('schema')=='industrial_judge_stages_v1':
        from .judge_stages import build_plan as stage_builder
        builder=lambda:stage_builder(plan['stage'])
    else:builder=build_plan
    if (sha(plan)!=auth.get('plan_sha256') or core!=builder()
            or not isinstance(session,str) or len(session)!=32 or any(c not in '0123456789abcdef' for c in session)):
        raise SpendingBlocked('probe plan/source/config changed; prepare and review a new plan')
    if (type(auth.get('max_calls')) is not int or not 1<=auth['max_calls']<=plan['max_calls']
            or type(auth.get('reservation_limit')) is not int
            or not 0<auth['reservation_limit']<=plan['reservation_limit']):
        raise SpendingBlocked('probe authorization must not expand the reviewed allowance')
    selected=[c for c in plan['cases'][:auth['max_calls']] if c['case_id']==case_id]
    if len(selected)!=1:raise SpendingBlocked('request outside fixed probe plan')
    cfg,_=control_snapshot();case=selected[0]
    return case,cfg,auth


def authorize_request(directory,case_id):
    case,cfg,auth=reviewed_request(directory,case_id);body=case['body']
    probe={'plan_sha256':auth['plan_sha256'],'case_id':case_id,'max_calls':auth['max_calls'],'reservation_limit':auth['reservation_limit']}
    if auth.get('retained_legacy_halt'):
        path=Path(directory)/'authorization.json'
        probe['retained_legacy_authorization']={'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    if auth.get('calibration_history'):
        path=Path(directory)/'authorization.json'
        probe['calibration_authorization']={'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    if auth.get('judge_history'):
        path=Path(directory)/'authorization.json'
        probe['judge_stage_authorization']={'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    if auth.get('cash_resumption'):
        path=Path(directory)/'authorization.json'
        probe['cash_resumption_authorization']={'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    if auth.get('bounded_protocol_cash'):
        path=Path(directory)/'authorization.json'
        probe['judge_protocol_authorization']={'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    purpose=('judge_stage_probe' if case.get('validation',{}).get('kind') in ('judge_stage','finish_review','judge_protocol_v2','judge_response_contract_v3','judge_finish_sample_v3','judge_reason_v4_sample','judge_nonfinish_calibration','judge_nonfinish_calibration_v2','judge_delegation_handoff_calibration','judge_nonfinish_v3_probe','judge_nonfinish_v3_remaining','judge_nonfinish_v4_probe','judge_nonfinish_v4_gap','judge_candidate_v4_sampling','judge_row1072_16k_probe','judge_candidate_remaining3','judge_codec_comprehension','judge_codec_sample','judge_selective_v2_calibration','judge_selective_v2_row1200','judge_approval_focus_calibration','judge_approval_focus_row1200','judge_approval_focus_v2_calibration','judge_approval_focus_v2_row1200','judge_delegate_focused_calibration','judge_delegate_focused_row1171','judge_delegate_v2_calibration','judge_delegate_v2_row1171','judge_delegate_80k_row984','judge_delegate_80k_row873_v2','judge_delegate_format_v3_calibration','judge_delegate_format_v3_sample','judge_delegate_material_v4_calibration','judge_delegate_material_v4_sample') else
             'fixed_calibration_probe' if case.get('validation') else 'fixed_contract_probe')
    r=_reserve_controlled(cfg,body['model'],case['input_reserved_bytes'],body['max_tokens'],body['messages'],body,
        purpose=purpose,request_scope='fixed_contract_probe:'+auth['plan_sha256'],
        probe=probe)
    return case,r


def run(directory):
    """Only a reviewed exact fixed plan; never calls business tools or changes gates."""
    directory=Path(directory);plan=json.loads((directory/'plan.json').read_text())
    _,_,auth=reviewed_request(directory,plan['cases'][0]['case_id'])
    rows=[]
    for listed in plan['cases'][:auth['max_calls']]:
        # Read credentials before reserving; an empty/missing key incurs no charge.
        key=credential(listed['body']['model'])
        case,reservation=authorize_request(directory,listed['case_id'])
        usage=None;status=None;failure=None;row=None;response_model=None;response_id=None
        try:
            with Client(timeout=load_budget()[0]['timeouts_seconds']['model_or_long_retrieval'],
                              transport=httpx.HTTPTransport(retries=0),trust_env=False,follow_redirects=False) as client:
                endpoint=case.get('endpoint',endpoint_for_model(case['body']['model']))
                if case['body']['model']==MODELS['judge']:
                    from .deepseek_transport import post
                    response=post(client,endpoint,key,case['body'],load_budget()[0]['timeouts_seconds']['model_or_long_retrieval'])
                else:
                    response=client.post(endpoint,headers={'Authorization':'Bearer '+key},json=case['body'])
            status=response.status_code
            wire=json.loads(response.request.content)
            if sha(wire)!=case['body_sha256']:raise ValueError('serialized fixed probe body mismatch')
            if status!=200:
                # Keep only safe diagnostics, never error messages/body text
                # which may echo credentials. Missing usage remains unknown.
                try:error_data=json.loads(json.dumps(response.json(),ensure_ascii=False).replace(key,'[REDACTED_KEY]'))
                except ValueError:error_data={}
                if not isinstance(error_data,dict):error_data={}
                usage=read_usage(error_data)
                error=error_data.get('error')
                code=error.get('code') if isinstance(error,dict) else None
                code=str(code) if type(code) in (str,int) else ''
                code=code if len(code)==4 and code.isascii() and code.isdecimal() else None
                persist(directory,{'reservation_id':reservation['id'],'event':'http_error',
                    'case_id':case['case_id'],'http_status':status,'business_error_code':code,
                    'response_sha256':hashlib.sha256(response.content).hexdigest(),'validated_usage':usage})
                raise RuntimeError('probe_http_error')
            data=response.json()
            # Save the receipt before validation, but scrub accidental key echoes.
            raw=json.dumps(data,ensure_ascii=False).replace(key,'[REDACTED_KEY]')
            data=json.loads(raw);usage=read_usage(data)
            response_model=data.get('model');response_id=data.get('request_id') or data.get('id')
            persist(directory,{'reservation_id':reservation['id'],'event':'response',
                'case_id':case['case_id'],'raw_response_sha256':hashlib.sha256(response.content).hexdigest(),
                'data':json.loads(raw),'wire_body_sha256':sha(wire),'actual_request_url':str(response.request.url),
                'response_read_audit':json.loads(json.dumps(response.extensions.get('industrial_response_read'),ensure_ascii=False).replace(key,'[REDACTED_KEY]')),
                'original_response_text':response.text if key not in response.text and key not in json.dumps(response.json(),ensure_ascii=False) else None,
                'original_response_body_b64':base64.b64encode(response.content).decode('ascii') if key not in response.text and key not in json.dumps(response.json(),ensure_ascii=False) else None})
            if usage is None:raise UsageUnverified('probe usage unverified')
            if usage['completion_tokens']>case['body']['max_tokens']:
                raise OutputLimitExceeded('probe total completion exceeded requested cap')
            if data.get('model')!=case['body']['model']:raise ValueError('probe model identity mismatch')
            message,_=decode(data)
            if case.get('validation'):
                if case['validation']['kind'] in ('judge_delegate_material_v4_calibration','judge_delegate_material_v4_sample'):from .judge_delegate_material_v4_campaign import validate_response
                elif case['validation']['kind'] in ('judge_delegate_format_v3_calibration','judge_delegate_format_v3_sample'):from .judge_delegate_format_v3_campaign import validate_response
                elif case['validation']['kind']=='judge_delegate_80k_row873_v2':from .judge_delegate_80k_row873_v2 import validate_response
                elif case['validation']['kind']=='judge_delegate_80k_row984':from .judge_delegate_80k_row984 import validate_response
                elif case['validation']['kind'] in ('judge_delegate_v2_calibration','judge_delegate_v2_row1171'):from .judge_delegate_v2_campaign import validate_response
                elif case['validation']['kind'] in ('judge_delegate_focused_calibration','judge_delegate_focused_row1171'):from .judge_delegate_focused_campaign import validate_response
                elif case['validation']['kind'] in ('judge_approval_focus_v2_calibration','judge_approval_focus_v2_row1200'):from .judge_approval_focus_v2_campaign import validate_response
                elif case['validation']['kind'] in ('judge_approval_focus_calibration','judge_approval_focus_row1200'):from .judge_approval_focus_campaign import validate_response
                elif case['validation']['kind'] in ('judge_selective_v2_calibration','judge_selective_v2_row1200'):from .judge_selective_v2_campaign import validate_response
                elif case['validation']['kind'] in ('judge_codec_comprehension','judge_codec_sample'):from .judge_oversized_codec_campaign import validate_response
                elif case['validation']['kind']=='judge_candidate_remaining3':from .judge_candidate_remaining3 import validate_response
                elif case['validation']['kind']=='judge_row1072_16k_probe':from .judge_row1072_16k_probe import validate_response
                elif case['validation']['kind']=='judge_candidate_v4_sampling':from .judge_candidate_v4_sampling import validate_response
                elif case['validation']['kind']=='judge_nonfinish_v4_gap':from .judge_nonfinish_v4_gap_probe import validate_response
                elif case['validation']['kind']=='judge_nonfinish_v4_probe':from .judge_nonfinish_v4_probe import validate_response
                elif case['validation']['kind']=='judge_nonfinish_v3_remaining':from .judge_nonfinish_v3_remaining import validate_response
                elif case['validation']['kind']=='judge_nonfinish_v3_probe':from .judge_nonfinish_v3_probe import validate_response
                elif case['validation']['kind']=='judge_delegation_handoff_calibration':from .judge_delegation_handoff_calibration import validate_response
                elif case['validation']['kind']=='judge_nonfinish_calibration_v2':from .judge_nonfinish_calibration_v2 import validate_response
                elif case['validation']['kind']=='judge_nonfinish_calibration':from .judge_nonfinish_calibration import validate_response
                elif case['validation']['kind']=='judge_reason_v4_sample':from .judge_reason_v4_sample import validate_response
                elif case['validation']['kind']=='judge_finish_sample_v3':from .judge_finish_sampling import validate_response
                elif case['validation']['kind']=='judge_response_contract_v3':from .judge_response_calibration import validate_response
                elif case['validation']['kind']=='judge_protocol_v2':from .judge_protocol_validation import validate_response
                elif case['validation']['kind']=='finish_review':from .finish_review import validate_response
                elif case['validation']['kind']=='judge_stage':from .judge_stages import validate_response
                else:from .calibration_batch import validate_response
                validate_response(case,message)
            else:
                calls=message.get('tool_calls') or []
                if len(calls)!=1:raise IncompleteResponseError('expected_one_synthetic_tool_call')
                fn=calls[0]['function']
                if fn['name']!='synthetic_echo' or json.loads(fn['arguments'])!={'value':7}:
                    raise ValueError('probe synthetic output mismatch')
            row={'case_id':case['case_id'],'model':case['body']['model'],'status':'observed_smoke_pass',
                'usage':usage,'formal_acceptance':False,'business_tool_executions':0}
        except Exception as error:
            failure=type(error).__name__
            row={'case_id':case['case_id'],'model':case['body']['model'],'status':'stopped',
                 'error_kind':failure,'http_status':status,'usage':usage,'formal_acceptance':False}
        finally:
            # A crash or failed durable settlement leaves the shared slot blocked.
            settlement=settle(reservation,usage,status,failure_reason=failure)
        if settlement and settlement.get('halt_reason') and failure is None:
            failure='SettlementHalted'
            row.update(status='stopped',error_kind=failure)
        if not failure and case.get('validation',{}).get('kind')=='judge_stage':
            from .judge_stages import record_pass
            record_pass(reservation['config'],case,directory/(reservation['id']+'_response.json'),reservation['id'],usage)
        row.update(requested_model=case['body']['model'],response_model=response_model,response_request_id=response_id,
                   model_identity_matches=response_model==case['body']['model'] if response_model is not None else None)
        rows.append(row)
        summary={'schema':'industrial_fixed_probe_observations_v1','rows':rows,'paid_attempts':len(rows),
                 'ordinary_paid_enabled':False,'total_output_acceptance_created':False,
                 'purpose_acceptance_created':False,'stopped_on_error':failure is not None}
        target=directory/('observations_'+reservation['id']+'.json')
        target.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
        if failure:break
    return summary
