"""Two exact v3 finish samples, with verified earlier calibration and old ledger."""
import hashlib,json
from pathlib import Path
from . import judge_review_response_contract as rc
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/judge_response_v3_live_20261109'


def verify_calibration():
    from .contract_probe import sha
    from .judge_stages import contract
    from .judge_response_calibration import validate_response
    proof_path=BASE/'representative_acceptance.json';proof=json.loads(proof_path.read_text())
    inventory=json.loads((BASE/'final_inventory.json').read_text())
    if hashlib.sha256(proof_path.read_bytes()).hexdigest()!=inventory.get(str(proof_path.relative_to(ROOT))):raise SpendingBlocked('calibration proof changed')
    if proof['protocol']!=rc.descriptor() or proof['api_contract']!=contract() or not proof['representatives_passed']:
        raise SpendingBlocked('calibration protocol, SDK, budget, route or credential revision changed')
    plan=json.loads(Path(proof['plan_path']).read_text())
    if sha(plan)!=proof['plan_sha256']:raise SpendingBlocked('calibration plan altered')
    if hashlib.sha256(Path(proof['summary_path']).read_bytes()).hexdigest()!=proof['summary_sha256']:raise SpendingBlocked('calibration summary changed')
    refs=proof['response_receipts']
    if len(refs)!=3 or {x['case_id'] for x in refs}!={'response_v3_0','response_v3_1','response_v3_2'}:raise SpendingBlocked('incomplete calibration proofs')
    for ref in refs:
        rp=Path(ref['path']);sp=Path(ref['settled_path'])
        if hashlib.sha256(rp.read_bytes()).hexdigest()!=ref['sha256'] or hashlib.sha256(sp.read_bytes()).hexdigest()!=ref['settled_sha256']:raise SpendingBlocked('calibration receipt changed')
        data=json.loads(rp.read_text());settled=json.loads(sp.read_text());case=next(c for c in plan['cases'] if c['case_id']==ref['case_id'])
        if (data.get('wire_body_sha256')!=case['body_sha256'] or data.get('actual_request_url')!=case['endpoint']
            or data['data'].get('model')!=case['body']['model'] or data['data']['choices'][0].get('finish_reason')!='stop'
            or settled.get('halt_reason') is not None or settled.get('http_status')!=200
            or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):raise SpendingBlocked('calibration response or settlement invalid')
        validate_response(case,data['data']['choices'][0]['message'])
    return {'proof_sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest(),'plan_sha256':proof['plan_sha256'],'row66_request_id':refs[0]['request_id']}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();calibration=verify_calibration();inventory=json.loads((BASE/'final_inventory.json').read_text());cases=[]
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect Judge route')
    for index in (50,133):
        directory=BASE/'next_finish_samples_offline'/('row_'+str(index));packet_path=directory/'packet.json';request_path=directory/'request.json'
        for path in (packet_path,request_path):
            if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('prepared input changed')
        packet=json.loads(packet_path.read_text());request=rc.render_request(packet)
        if request!=json.loads(request_path.read_text()) or packet['row']!=index:raise SpendingBlocked('prepared protocol changed')
        body=request['body'];n=request['input_reserved_bytes']
        if request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens'] or body['reasoning_effort']!='max' or body['thinking']!={'type':'enabled'}:raise SpendingBlocked('prepared input/output mismatch')
        cases.append({'case_id':'finish_sample_'+str(index),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),
            'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
            'validation':{'kind':'judge_finish_sample_v3','row':index,'response_contract':rc.descriptor()}})
    return {'schema':'industrial_judge_finish_sampling_v3','api_profile_sha256':PROFILE_SHA256,'api':provenance(),
        'stage_contract':contract(),'calibration_reuse':calibration,'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,
        'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':2,'reservation_limit':sum(c['reservation_units'] for c in cases),
        'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'two finish samples only, not candidate or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=rc.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!='acceptable':raise ValueError('semantic finding requires review; stop remaining samples')
    return value
