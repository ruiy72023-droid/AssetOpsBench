"""One fixed row133 request under the versioned 800-character reason policy."""
import hashlib,json
from pathlib import Path
from . import judge_reason_policy_v4 as policy
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
PREVIOUS=ROOT/'artifacts/industrial/finish_samples_20261109'
RELEASE=ROOT/'artifacts/industrial/judge_response_v3_live_20261109'


def verify_history():
    from .judge_finish_sampling import verify_calibration
    from .contract_probe import sha
    calibration=verify_calibration();inv=json.loads((PREVIOUS/'final_inventory.json').read_text())
    paths=[PREVIOUS/'campaign/plan.json',PREVIOUS/'receipt_verified_summary.json',PREVIOUS/'proposed_reason_bound_audit.json']
    for path in paths:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inv.get(str(path.relative_to(ROOT))):raise SpendingBlocked('old row50 evidence changed')
    oldplan=json.loads(paths[0].read_text());summary=json.loads(paths[1].read_text());row=summary['rows'][0]
    if row['row']!=50 or row['request_id']!='fa537a29-6713-44de-9939-8683ba736493' or row['settlement_halt_reason']!='ValidationError':raise SpendingBlocked('old row50 failure mismatch')
    rp=PREVIOUS/'campaign'/(row['reservation_id']+'_response.json')
    if hashlib.sha256(rp.read_bytes()).hexdigest()!=inv.get(str(rp.relative_to(ROOT))):raise SpendingBlocked('old row50 response changed')
    response=json.loads(rp.read_text());case=oldplan['cases'][0]
    if response.get('wire_body_sha256')!=case['body_sha256'] or response.get('actual_request_url')!=case['endpoint'] or response['data'].get('model')!=case['body']['model'] or response['data']['choices'][0]['finish_reason']!='stop':raise SpendingBlocked('old row50 wire proof mismatch')
    value=json.loads(response['data']['choices'][0]['message']['content']);packet=json.loads(case['body']['messages'][1]['content'])
    if len(value['reason'])!=414 or policy.validate_historical(packet,value)['verdict']!='acceptable':raise SpendingBlocked('row50 historical v4 check failed')
    priorplan=json.loads((RELEASE/'campaign/plan.json').read_text());priorproof=json.loads((RELEASE/'representative_acceptance.json').read_text());verdicts=[]
    for ref in sorted(priorproof['response_receipts'],key=lambda x:x['case_id']):
        r=json.loads(Path(ref['path']).read_text());case=next(c for c in priorplan['cases'] if c['case_id']==ref['case_id']);value=json.loads(r['data']['choices'][0]['message']['content'])
        verdicts.append(policy.validate_historical(json.loads(case['body']['messages'][1]['content']),value)['verdict'])
    if verdicts!=['acceptable','error','uncertain']:raise SpendingBlocked('historical v4 positive/negative/unknown mismatch')
    return {'prior_calibration':calibration,'row50_response_sha256':hashlib.sha256(rp.read_bytes()).hexdigest(),'row50_request_id':row['request_id'],
        'row50_historical_rule_check':True,'row50_old_settlement_halt_preserved':True,'row50_formal_acceptance':False,'historical_verdicts':verdicts}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();history=verify_history();inventory=json.loads((RELEASE/'final_inventory.json').read_text());path=RELEASE/'next_finish_samples_offline/row_133/packet.json'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('frozen row133 packet changed')
    packet=policy.bind(json.loads(path.read_text()));request=policy.render_request(packet);body=request['body'];n=request['input_reserved_bytes']
    if (MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions'
        or request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens']
        or body['reasoning_effort']!='max' or body['thinking']!={'type':'enabled'}):raise SpendingBlocked('row133 route or limits changed')
    case={'case_id':'reason_v4_row_133','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),
        'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_reason_v4_sample','row':133,'reason_policy':policy.descriptor()}}
    return {'schema':'industrial_judge_reason_v4_sample','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'history':history,'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':case['endpoint'],
        'cases':[case],'max_calls':1,'reservation_limit':case['reservation_units'],'cash_reservation_upper_micro_cny':n*2+8192*8,
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'row133 only; no common dataset or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=policy.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!='acceptable':raise ValueError('semantic finding needs review; halt')
    return value
