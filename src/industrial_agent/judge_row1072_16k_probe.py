"""Explicit one-shot 16K diagnostic for one changed row 1072 request."""
import base64,hashlib,json
from pathlib import Path
from . import judge_row1072_protocol_v1 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/row1072_16k_20261109'
OLD=ROOT/'artifacts/industrial/candidate_action_audit_20261109'
PACKET=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109/prepared_nonfinish_v4/row_1072/packet.json'

def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inventory=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inventory.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('row1072 source evidence changed')
    summary=json.loads((OLD/'receipt_verified_summary.json').read_text());old=next(x for x in summary['rows'] if x['row']==1072);oldplan=json.loads((OLD/'calibration/plan.json').read_text());oldcase=next(x for x in oldplan['cases'] if x['case_id']=='candidate_v4_row_1072');rp=OLD/'calibration'/(old['reservation_id']+'_response.json');saved=json.loads(rp.read_text());raw=base64.b64decode(saved['original_response_body_b64']);settled=json.loads((Path(cfg['receipt_directory'])/(old['reservation_id']+'_settled.json')).read_text())
    if (hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data'] or saved['wire_body_sha256']!=oldcase['body_sha256'] or old['finish_reason']!='length' or old['judgment'] is not None or old['usage']['completion_tokens']!=8192 or old['usage']['completion_tokens_details']['reasoning_tokens']!=8192 or settled.get('halt_reason')!='IncompleteResponseError' or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None):raise SpendingBlocked('prior truncation evidence invalid')
    packet=json.loads(PACKET.read_text());request=protocol.render(packet);body=request['body'];n=request['input_reserved_bytes'];facts=protocol.plan_facts(packet['original_actor_visible_state'])
    if packet['row']!=1072 or packet['action']!='delegate_workorder' or facts['minimum_disposition']!='eligible_for_semantic_review' or n>cfg['max_input_bytes'] or body['max_tokens']!=16384 or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or sha(body)==oldcase['body_sha256'] or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('row1072 request scope mismatch')
    case={'case_id':'candidate_row1072_16k_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+16384,'validation':{'kind':'judge_row1072_16k_probe','name':'row1072_changed_guidance_16k','protocol':protocol.base.descriptor()}}
    return {'schema':'industrial_judge_row1072_16k_probe','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'old_failed_response_sha256':hashlib.sha256(raw).hexdigest(),'old_reservation_id':old['reservation_id'],'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':n+16384,'cash_reservation_upper_micro_cny':n*2+16384*8,'max_output_tokens_each':16384,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one changed row1072 request; no other samples or training acceptance'}

def validate_response(case,message):
    packet=json.loads(case['body']['messages'][1]['content']);return protocol.validate(packet,message)
