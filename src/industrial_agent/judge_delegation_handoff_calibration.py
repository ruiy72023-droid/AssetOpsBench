"""Six fixed synthetic delegation/handoff cases, with retained financial history."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v2 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/delegation_handoff_calibration_20261109'
PRIOR=ROOT/'artifacts/industrial/handoff_receipt_v2_calibration_20261109'
FIXTURES=ROOT/'data/industrial/delegation_handoff_calibration_fixtures_20261109.json'


def verify_prior():
    from .contract_probe import sha
    from .judge_stages import contract
    from .judge_nonfinish_calibration_v2 import validate_response
    proof_path=PRIOR/'v2_representative_acceptance.json';inventory=json.loads((PRIOR/'final_inventory.json').read_text())
    if hashlib.sha256(proof_path.read_bytes()).hexdigest()!=inventory.get(str(proof_path.relative_to(ROOT))):raise SpendingBlocked('prior calibration proof changed')
    proof=json.loads(proof_path.read_text());summary_path=Path(proof['summary_path']);plan=json.loads((PRIOR/'calibration/plan.json').read_text())
    if (proof['protocol']!=protocol.descriptor() or plan['stage_contract']!=contract() or sha(plan)!=proof['plan_sha256']
        or hashlib.sha256(summary_path.read_bytes()).hexdigest()!=proof['summary_sha256']):raise SpendingBlocked('prior protocol, route, credential or proof changed')
    refs=proof['response_receipts']
    if len(refs)!=3 or {r['case_id'] for r in refs}!={'nonfinish_v2_cal_0','nonfinish_v2_cal_1','nonfinish_v2_cal_2'}:raise SpendingBlocked('three prior representative results required')
    for r in refs:
        path=Path(r['path']);settled_path=Path(r['settled_path'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=r['sha256'] or hashlib.sha256(settled_path.read_bytes()).hexdigest()!=r['settled_sha256']:raise SpendingBlocked('prior receipt changed')
        saved=json.loads(path.read_text());settled=json.loads(settled_path.read_text());case=next(c for c in plan['cases'] if c['case_id']==r['case_id'])
        if (saved.get('wire_body_sha256')!=case['body_sha256'] or saved.get('actual_request_url')!=case['endpoint']
            or saved['data'].get('model')!=case['body']['model'] or saved['data']['choices'][0].get('finish_reason')!='stop'
            or settled.get('http_status')!=200 or settled.get('halt_reason') is not None or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):raise SpendingBlocked('prior response/settlement invalid')
        validate_response(case,saved['data']['choices'][0]['message'])
    return {'prior_proof_sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest(),'prior_plan_sha256':sha(plan)}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();prior=verify_prior();inventory_path=BASE/'prelaunch_inventory.json';inventory=json.loads(inventory_path.read_text())
    required=[FIXTURES,protocol.SPEC,Path(protocol.__file__),ROOT/'src/industrial_agent/schemas.py',ROOT/'src/industrial_agent/state/protocol.py']
    for path in required:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('frozen fixtures or action sources changed')
    fixture=json.loads(FIXTURES.read_text());gold=['acceptable','error','uncertain','acceptable','error','uncertain']
    if fixture.get('synthetic_only') is not True or len(fixture['cases'])!=6 or [c['expected_verdict_local_only'] for c in fixture['cases']]!=gold:raise SpendingBlocked('fixed six-case calibration mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect Judge route')
    cases=[]
    for i,c in enumerate(fixture['cases']):
        packet=protocol.build_packet(c['row'],2000+i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];facts=protocol.assess(packet)
        if facts['minimum_disposition']!=c['local_necessary_disposition'] or facts['minimum_disposition']=='error' and gold[i]!='error' or facts['minimum_disposition']=='uncertain' and gold[i]!='uncertain':raise SpendingBlocked('local necessary condition inconsistent with fixture')
        if request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens'] or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('calibration limits or reasoning changed')
        if 'expected_verdict_local_only' in body['messages'][1]['content'] or 'local_necessary_disposition' in body['messages'][1]['content']:raise SpendingBlocked('local expected verdict leaked')
        cases.append({'case_id':'delegate_handoff_cal_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
            'validation':{'kind':'judge_delegation_handoff_calibration','name':c['name'],'expected_calibration_verdict':gold[i],'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_delegation_handoff_calibration_v1','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'prior_calibration':prior,'prelaunch_inventory_sha256':hashlib.sha256(inventory_path.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],
        'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':6,
        'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'six synthetic delegation/handoff cases only; no real business tools, candidate acceptance or training'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:raise ValueError('delegation/handoff calibration verdict mismatch')
    return value
