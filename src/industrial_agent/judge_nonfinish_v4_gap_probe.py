"""Two fixed v4 handoff cases; retained cross-version evidence, serial stop."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v4 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/nonfinish_v4_crossversion_20261109'
OLD=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109'
PRIOR=ROOT/'artifacts/industrial/nonfinish_v4_live_20261109'
FIXTURES=ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json'

def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    from .judge_nonfinish_v4_probe import verify_prior
    verify_prior();cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for key,h in inv.items():
        if hashlib.sha256((ROOT/key).read_bytes()).hexdigest()!=h:raise SpendingBlocked('cross-version evidence or inputs changed')
    prior=json.loads((PRIOR/'calibration_receipt_verified_summary.json').read_text());offline=json.loads((BASE/'offline_reuse.json').read_text())
    if not prior.get('handoff_missing_evidence_case_passed') or prior.get('paid_attempts')!=1 or offline.get('remaining_v4_live_gaps')!=[3,4] or len(offline['results'])!=5:raise SpendingBlocked('prior evidence or scope mismatch')
    jobs=[json.loads(x) for x in (OLD/'v4_offline/requests.jsonl').read_text().splitlines()];gold=json.loads((OLD/'v4_offline/local_expected_not_sent.json').read_text());fixture=json.loads(FIXTURES.read_text());cases=[]
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('model mismatch')
    for i in (3,4):
        packet=protocol.build_packet(fixture['cases'][i]['row'],2000+i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];g=gold[i]
        if jobs[i]['packet']!=packet or jobs[i]['request']!=request or g['local_conditions']!=protocol.assess(packet) or g['expected_verdict']!=('acceptable' if i==3 else 'error') or request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('fixed case mismatch')
        cases.append({'case_id':'nonfinish_v4_handoff_gap_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_nonfinish_v4_gap','name':g['name'],'expected_calibration_verdict':g['expected_verdict'],'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_nonfinish_v4_gap_probe','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'offline_reuse_sha256':hashlib.sha256((BASE/'offline_reuse.json').read_bytes()).hexdigest(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':2,'reservation_limit':sum(x['reservation_units'] for x in cases),'cash_reservation_upper_micro_cny':sum(x['input_reserved_bytes']*2+8192*8 for x in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'two synthetic v4 handoff cases, historical delegation evidence remains v3; no dataset or training acceptance'}

def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('tool calls forbidden')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:raise ValueError('unexpected verdict')
    return value
