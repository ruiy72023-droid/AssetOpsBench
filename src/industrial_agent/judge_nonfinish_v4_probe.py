"""One changed-input v4 verification for the truncated handoff fixture."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v4 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
OLD=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109'
BASE=ROOT/'artifacts/industrial/nonfinish_v4_live_20261109'
FIXTURES=ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json'


def verify_prior():
    from .judge_nonfinish_v3_remaining import verify_prior as earlier
    from .contract_probe import sha
    from .judge_stages import contract
    previous=earlier();inv=json.loads((OLD/'final_inventory.json').read_text());plan_path=OLD/'calibration/plan.json';summary_path=OLD/'calibration_receipt_verified_summary.json';proof_path=OLD/'partial_validation_evidence.json'
    for path in (plan_path,summary_path,proof_path):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inv.get(str(path.relative_to(ROOT))):raise SpendingBlocked('prior v3 evidence changed')
    plan=json.loads(plan_path.read_text());summary=json.loads(summary_path.read_text());proof=json.loads(proof_path.read_text())
    if (sha(plan)!=proof['plan_sha256'] or plan['stage_contract']!=contract() or hashlib.sha256(summary_path.read_bytes()).hexdigest()!=proof['summary_sha256']
        or summary['paid_attempts']!=5 or [r['case_passed'] for r in summary['rows']]!=[True,True,True,True,False]):raise SpendingBlocked('prior v3 partial result mismatch')
    ref=next(x for x in proof['response_receipts'] if x['case_id']=='delegate_handoff_v3_5');rp=Path(ref['response_path']);sp=Path(ref['settled_path'])
    if hashlib.sha256(rp.read_bytes()).hexdigest()!=ref['response_sha256'] or hashlib.sha256(sp.read_bytes()).hexdigest()!=ref['settled_sha256']:raise SpendingBlocked('prior truncation receipts changed')
    saved=json.loads(rp.read_text());settled=json.loads(sp.read_text());data=saved['data'];case=plan['cases'][-1];usage=data.get('usage') or {};message=data['choices'][0]['message']
    if (saved['wire_body_sha256']!=case['body_sha256'] or saved['actual_request_url']!=case['endpoint'] or data.get('model')!=case['body']['model']
        or data['choices'][0]['finish_reason']!='length' or message.get('content') or usage.get('completion_tokens')!=8192
        or (usage.get('completion_tokens_details') or {}).get('reasoning_tokens')!=8192 or settled.get('halt_reason')!='IncompleteResponseError'
        or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):raise SpendingBlocked('prior truncation or usage mismatch')
    return {'earlier_calibration':previous,'old_failed_body_sha256':case['body_sha256'],'old_request_id':ref['request_id'],'old_response_sha256':ref['response_sha256']}


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();prior=verify_prior();inventory_path=BASE/'prelaunch_inventory.json';inventory=json.loads(inventory_path.read_text())
    prepared=OLD/'v4_offline';jobs_path=prepared/'requests.jsonl';gold_path=prepared/'local_expected_not_sent.json'
    required=[FIXTURES,protocol.SPEC,Path(protocol.__file__),ROOT/'src/industrial_agent/schemas.py',ROOT/'src/industrial_agent/state/protocol.py',jobs_path,gold_path]
    for path in required:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('v4 source/fixtures changed')
    jobs=[json.loads(x) for x in jobs_path.read_text().splitlines()];gold=json.loads(gold_path.read_text());fixture=json.loads(FIXTURES.read_text())
    if fixture.get('synthetic_only') is not True or len(jobs)!=6 or len(gold)!=6 or gold[5]['expected_verdict']!='uncertain':raise SpendingBlocked('unexpected v4 fixture scope')
    job=jobs[5];packet=protocol.build_packet(fixture['cases'][5]['row'],2005);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes']
    if (job['case_id']!='delegate_handoff_v4_5' or job['packet']!=packet or job['request']!=request or gold[5]['local_conditions']!=protocol.assess(packet)):
        raise SpendingBlocked('v4 fixture/packet mismatch')
    if (MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions'
        or request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens']
        or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or sha(body)==prior['old_failed_body_sha256']):raise SpendingBlocked('v4 route, limits, or changed-input requirement failed')
    case={'case_id':'nonfinish_v4_handoff_unknown_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,
        'validation':{'kind':'judge_nonfinish_v4_probe','name':gold[5]['name'],'expected_calibration_verdict':'uncertain','protocol':protocol.descriptor()}}
    return {'schema':'industrial_judge_nonfinish_v4_single_probe','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),
        'previous_evidence':prior,'prelaunch_inventory_sha256':hashlib.sha256(inventory_path.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],
        'spending_control_sha256':control_sha,'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':case['reservation_units'],
        'cash_reservation_upper_micro_cny':n*2+8192*8,'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,
        'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,
        'acceptance_scope':'one v4 handoff missing-operations-map case only; no complete protocol, dataset or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!='uncertain':raise ValueError('v4 missing-evidence verdict mismatch')
    return value
