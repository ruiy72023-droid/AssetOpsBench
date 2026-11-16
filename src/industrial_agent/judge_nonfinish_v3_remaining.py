"""Five remaining exact v3 delegation/handoff fixtures; reuse prior v3 result."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v3 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109'
PRIOR=ROOT/'artifacts/industrial/nonfinish_v3_live_20261109'
ORIGINAL=ROOT/'artifacts/industrial/delegation_handoff_calibration_20261109'
FIXTURES=ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v3_20261109.json'
INDEXES=(0,1,3,4,5)


def verify_prior():
    from .contract_probe import sha
    from .judge_stages import contract
    from .judge_nonfinish_v3_probe import validate_response
    inv=json.loads((PRIOR/'final_inventory.json').read_text());proof_path=PRIOR/'one_case_passed_evidence.json';plan_path=PRIOR/'calibration/plan.json';remaining_path=PRIOR/'remaining_cases_offline.json'
    for path in (proof_path,plan_path,remaining_path):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inv.get(str(path.relative_to(ROOT))):raise SpendingBlocked('prior v3 evidence or remaining list changed')
    proof=json.loads(proof_path.read_text());plan=json.loads(plan_path.read_text());rp=Path(proof['response_path']);sp=Path(proof['settled_path']);summary=Path(proof['summary_path'])
    if (proof['protocol']!=protocol.descriptor() or plan['stage_contract']!=contract() or sha(plan)!=proof['plan_sha256']
        or hashlib.sha256(rp.read_bytes()).hexdigest()!=proof['response_sha256'] or hashlib.sha256(sp.read_bytes()).hexdigest()!=proof['settled_sha256']
        or hashlib.sha256(summary.read_bytes()).hexdigest()!=proof['summary_sha256']):raise SpendingBlocked('prior v3 model, SDK, credential or receipts changed')
    saved=json.loads(rp.read_text());settled=json.loads(sp.read_text());case=plan['cases'][0]
    if (saved['wire_body_sha256']!=case['body_sha256'] or saved['actual_request_url']!=case['endpoint'] or saved['data'].get('model')!=case['body']['model']
        or saved['data']['choices'][0]['finish_reason']!='stop' or settled.get('http_status')!=200 or settled.get('halt_reason') is not None
        or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):raise SpendingBlocked('prior v3 wire/financial proof invalid')
    validate_response(case,saved['data']['choices'][0]['message'])
    remaining=json.loads(remaining_path.read_text())
    if remaining.get('reused_passed_case_id')!='delegate_handoff_v3_2' or len(remaining.get('cases',[]))!=5:raise SpendingBlocked('prior remaining mapping mismatch')
    return {'request_id':proof['request_id'],'body_sha256':case['body_sha256'],'proof_sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest()}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();prior=verify_prior();inventory_path=BASE/'prelaunch_inventory.json';inventory=json.loads(inventory_path.read_text())
    jobs_path=ORIGINAL/'v3_offline/requests.jsonl';gold_path=ORIGINAL/'v3_offline/local_expected_not_sent.json';remaining_path=PRIOR/'remaining_cases_offline.json'
    required=[FIXTURES,protocol.SPEC,Path(protocol.__file__),ROOT/'src/industrial_agent/schemas.py',ROOT/'src/industrial_agent/state/protocol.py',jobs_path,gold_path,remaining_path]
    for path in required:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('v3 source or fixture inputs changed')
    jobs=[json.loads(x) for x in jobs_path.read_text().splitlines()];gold=json.loads(gold_path.read_text());fixture=json.loads(FIXTURES.read_text());remaining=json.loads(remaining_path.read_text())
    if fixture.get('synthetic_only') is not True or len(jobs)!=6 or len(gold)!=6:raise SpendingBlocked('invalid v3 fixture scope')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect Judge route')
    cases=[]
    for i in INDEXES:
        job=jobs[i];g=gold[i];packet=protocol.build_packet(fixture['cases'][i]['row'],2000+i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];facts=protocol.assess(packet)
        if (job['case_id']!='delegate_handoff_v3_'+str(i) or g['case_id']!=i or job['packet']!=packet or job['request']!=request
            or g['local_conditions']!=facts or g['expected_verdict']!=fixture['cases'][i]['expected_verdict_local_only']):raise SpendingBlocked('v3 fixture, packet or local gold changed')
        rec=next((x for x in remaining['cases'] if x['case_id']==job['case_id']),None)
        if not rec or rec['body_sha256']!=request['body_sha256'] or rec['input_reserved_bytes']!=n:raise SpendingBlocked('remaining case was not the frozen reviewed input')
        if request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens'] or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or sha(body)==prior['body_sha256']:raise SpendingBlocked('scope, duplicate, limits or reasoning mismatch')
        cases.append({'case_id':job['case_id'],'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
            'validation':{'kind':'judge_nonfinish_v3_remaining','name':g['name'],'expected_calibration_verdict':g['expected_verdict'],'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_nonfinish_v3_remaining','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'previous_evidence':prior,'prelaunch_inventory_sha256':hashlib.sha256(inventory_path.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],
        'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':5,'reservation_limit':sum(c['reservation_units'] for c in cases),
        'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,
        'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'five synthetic v3 cases plus exact reuse of one prior; not dataset or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:raise ValueError('v3 representative verdict mismatch')
    return value
