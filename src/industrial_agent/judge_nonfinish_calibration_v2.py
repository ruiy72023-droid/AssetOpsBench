"""Three exact v2 synthetic checks after a repaired handoff receipt schema."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v2 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/handoff_receipt_v2_calibration_20261109'
OLD=ROOT/'artifacts/industrial/nonfinish_protocol_20261109'
FIXTURES=ROOT/'data/industrial/nonfinish_remote_calibration_fixtures_20261109.json'


def verify_prior():
    from .judge_nonfinish_calibration import verify_prior as finish_prior
    from .contract_probe import sha
    previous=finish_prior();inventory=json.loads((OLD/'final_inventory.json').read_text());summary_path=OLD/'calibration_receipt_verified_summary.json';plan_path=OLD/'calibration/plan.json'
    for path in (summary_path,plan_path):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('previous v1 evidence changed')
    summary=json.loads(summary_path.read_text());plan=json.loads(plan_path.read_text())
    if summary['paid_attempts']!=1 or summary['representative_calibration_passed'] is not False or len(summary['rows'])!=1:raise SpendingBlocked('previous v1 stop mismatch')
    row=summary['rows'][0];response=OLD/'calibration'/(row['reservation_id']+'_response.json')
    if hashlib.sha256(response.read_bytes()).hexdigest()!=inventory.get(str(response.relative_to(ROOT))):raise SpendingBlocked('previous response changed')
    data=json.loads(response.read_text());case=plan['cases'][0]
    if (data['wire_body_sha256']!=case['body_sha256'] or sha(case['body'])!=case['body_sha256'] or data['actual_request_url']!=case['endpoint']
       or data['data'].get('model')!=case['body']['model'] or row['settlement_halt_reason']!='ValueError'
       or row['cash_usage']['usage_based_peak_upper_micro_cny']!=7714):raise SpendingBlocked('previous v1 response/settlement mismatch')
    return {'finish_evidence':previous,'old_failed_body_sha256':case['body_sha256'],'old_request_id':row['request_id'],'old_reservation_id':row['reservation_id']}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();previous=verify_prior();inventory_path=BASE/'prelaunch_inventory.json';inventory=json.loads(inventory_path.read_text());prepared=BASE/'calibration_v2_offline';jobs_path=prepared/'requests.jsonl';gold_path=prepared/'local_expected_not_sent.json'
    required=[FIXTURES,protocol.SPEC,Path(protocol.__file__),ROOT/'src/industrial_agent/schemas.py',ROOT/'src/industrial_agent/state/protocol.py',jobs_path,gold_path]
    for path in required:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('frozen v2 source or inputs changed')
    jobs=[json.loads(x) for x in jobs_path.read_text().splitlines()];gold=json.loads(gold_path.read_text());fixtures=json.loads(FIXTURES.read_text())
    if (fixtures.get('synthetic_only') is not True or len(jobs)!=3 or len(gold)!=3 or
        [c['expected_verdict'] for c in gold]!=['acceptable','error','uncertain']):raise SpendingBlocked('fixed v2 three-way fixture mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect Judge route')
    cases=[]
    for i,(job,g) in enumerate(zip(jobs,gold)):
        packet=protocol.build_packet(fixtures['cases'][i]['row'],1000+i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];facts=protocol.assess(packet)
        if (job['case_id']!='nonfinish_v2_cal_'+str(i) or g['case_id']!=i or packet!=job['packet'] or request!=job['request']
           or facts!=g['local_conditions'] or facts['minimum_disposition']!={'acceptable':'eligible_for_semantic_review','error':'error','uncertain':'uncertain'}[g['expected_verdict']]):raise SpendingBlocked('v2 fixture/packet mismatch')
        if request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens'] or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('v2 limits or reasoning changed')
        cases.append({'case_id':job['case_id'],'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
            'validation':{'kind':'judge_nonfinish_calibration_v2','name':g['fixture_name'],'expected_calibration_verdict':g['expected_verdict'],'protocol':protocol.descriptor()}})
    if cases[0]['body_sha256']==previous['old_failed_body_sha256']:raise SpendingBlocked('old failed request cannot be replayed')
    return {'schema':'industrial_judge_nonfinish_calibration_v2','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'previous_evidence':previous,'prelaunch_inventory_sha256':hashlib.sha256(inventory_path.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],
        'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':3,
        'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'three synthetic v2 nonfinish cases only; no candidate acceptance, real handoff or training'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:raise ValueError('v2 calibration verdict mismatch')
    return value
