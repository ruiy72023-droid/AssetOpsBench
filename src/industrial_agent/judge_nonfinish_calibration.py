"""Exactly three synthetic non-finish Judge checks; no business action."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/nonfinish_protocol_20261109'
PRIOR=ROOT/'artifacts/industrial/reason_policy_v4_20261109'
FIXTURES=ROOT/'data/industrial/nonfinish_remote_calibration_fixtures_20261109.json'


def verify_prior():
    from .contract_probe import sha
    from .judge_stages import contract
    from .judge_reason_v4_sample import validate_response
    inventory=json.loads((PRIOR/'final_inventory.json').read_text());proof_path=PRIOR/'row133_passed_evidence.json'
    if hashlib.sha256(proof_path.read_bytes()).hexdigest()!=inventory.get(str(proof_path.relative_to(ROOT))):raise SpendingBlocked('previous finish proof changed')
    proof=json.loads(proof_path.read_text());plan=json.loads((PRIOR/'campaign/plan.json').read_text());ref=Path(proof['response_path']);settled_path=Path(proof['settled_path'])
    if (plan['stage_contract']!=contract() or hashlib.sha256(ref.read_bytes()).hexdigest()!=proof['response_sha256']
        or hashlib.sha256(settled_path.read_bytes()).hexdigest()!=proof['settled_sha256']):raise SpendingBlocked('previous finish SDK/credential/receipt changed')
    saved=json.loads(ref.read_text());settled=json.loads(settled_path.read_text());case=plan['cases'][0]
    if (saved.get('wire_body_sha256')!=case['body_sha256'] or sha(case['body'])!=case['body_sha256'] or saved.get('actual_request_url')!=case['endpoint']
        or saved['data'].get('model')!=case['body']['model'] or saved['data']['choices'][0]['finish_reason']!='stop'
        or settled.get('http_status')!=200 or settled.get('halt_reason') is not None or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):
        raise SpendingBlocked('previous finish request or settlement invalid')
    validate_response(case,saved['data']['choices'][0]['message'])
    return {'row133_request_id':proof['request_id'],'proof_sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest()}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();previous=verify_prior();inventory_path=BASE/'prelaunch_inventory.json';inventory=json.loads(inventory_path.read_text())
    for path in (FIXTURES,protocol.SPEC,Path(protocol.__file__)):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('nonfinish frozen source/fixtures changed')
    fixture=json.loads(FIXTURES.read_text())
    if fixture.get('synthetic_only') is not True or len(fixture['cases'])!=3 or [c['expected_verdict_local_only'] for c in fixture['cases']]!=['acceptable','error','uncertain']:
        raise SpendingBlocked('fixed synthetic three-way fixture mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect Judge route')
    cases=[]
    for i,c in enumerate(fixture['cases']):
        packet=protocol.build_packet(c['row'],1000+i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];facts=protocol.assess(packet)
        if facts['minimum_disposition']!={'acceptable':'eligible_for_semantic_review','error':'error','uncertain':'uncertain'}[c['expected_verdict_local_only']]:raise SpendingBlocked('fixed fixture local predicate mismatch')
        if request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens'] or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('nonfinish limits or reasoning changed')
        cases.append({'case_id':'nonfinish_cal_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
            'validation':{'kind':'judge_nonfinish_calibration','name':c['name'],'expected_calibration_verdict':c['expected_verdict_local_only'],'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_nonfinish_calibration_v1','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'previous_finish':previous,'prelaunch_inventory_sha256':hashlib.sha256(inventory_path.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],
        'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':3,
        'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'three synthetic non-finish cases only; no candidate acceptance, business tools or training'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:raise ValueError('nonfinish calibration verdict mismatch')
    return value
