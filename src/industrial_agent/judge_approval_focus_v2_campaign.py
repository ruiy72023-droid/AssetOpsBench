"""Fixed v2 approval calibration followed by one bounded row1200 review."""
import base64,hashlib,json
from pathlib import Path
from . import judge_approval_focus_v1 as v1,judge_approval_focus_v2 as v2,judge_nonfinish_protocol_v4 as proto
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/focused_v2_row1200_20261109'
OLD=ROOT/'artifacts/industrial/focused_row1200_20261109'
ORIG=ROOT/'artifacts/industrial/oversized_context_20261109'

def build_plan(mode):
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inv.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('focus v2 source evidence changed')
    previous=json.loads((OLD/'calibration_verified.json').read_text());proof=json.loads((OLD/'partial_evidence.json').read_text());r=previous['rows'][1]
    saved=json.loads((OLD/'calibration'/(r['reservation_id']+'_response.json')).read_text());raw=base64.b64decode(saved['original_response_body_b64']);settled=json.loads((Path(cfg['receipt_directory'])/(r['reservation_id']+'_settled.json')).read_text())
    if previous['paid_attempts']!=2 or previous['passed_cases']!=1 or not proof['hash_negative_truncated'] or proof['focus_v2_live_tested'] or r['finish_reason']!='length' or r['usage']['completion_tokens']!=8192 or r['usage']['completion_tokens_details']['reasoning_tokens']!=8192 or hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data'] or saved['data']['choices'][0]['message'].get('content') or settled.get('halt_reason')!='IncompleteResponseError' or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None:raise SpendingBlocked('old failed calibration evidence mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect route')
    cases=[]
    if mode=='calibration':
        for i in range(4):
            packet,_,_,expected,eid=v1.synthetic_fixture(i);body,n=v2.body_for(packet,[eid] if i==3 else []);facts=proto.assess(packet)
            if n>cfg['max_input_bytes'] or (facts['minimum_disposition']!='eligible_for_semantic_review' and facts['minimum_disposition']!=expected):raise SpendingBlocked('invalid v2 synthetic fixture')
            cases.append({'case_id':'approval_focus_v2_synthetic_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_approval_focus_v2_calibration','packet':packet,'expected_local_only':expected,'required_evidence_id':eid if i!=3 else None}})
    elif mode=='row1200':
        proof=json.loads((BASE/'calibration_verified.json').read_text());inventory=json.loads((BASE/'calibration_inventory.json').read_text())
        for name,h in inventory.items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('focus v2 calibration proof changed')
        if proof.get('paid_attempts')!=4 or proof.get('passed_cases')!=4 or not proof.get('all_financial_settlements_clean'):raise SpendingBlocked('focus v2 not calibrated')
        packet=json.loads((ORIG/'row_1200/packet.json').read_text());saved=json.loads((OLD/'focus_v2_row1200_offline.json').read_text());body,n=v2.body_for(packet);audit=json.loads((OLD/'source_audit.json').read_text());payload=json.loads(body['messages'][1]['content'])
        if packet['row']!=1200 or saved!={'body':body,'input_reserved_bytes':n,'remote_accepted':False} or n>cfg['max_input_bytes'] or payload['actor_visible_state']!=packet['original_actor_visible_state'] or payload['unexpanded_evidence_ids'] or audit['expanded_evidence_count']!=26 or not audit['all_actor_visible_state_fields_retained']:raise SpendingBlocked('focus v2 row scope mismatch')
        cases=[{'case_id':'approval_focus_v2_row1200_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_approval_focus_v2_row1200','packet':packet}}]
    else:raise SpendingBlocked('invalid focus v2 mode')
    return {'schema':'industrial_judge_approval_focus_v2_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(x['reservation_units'] for x in cases),'cash_reservation_upper_micro_cny':sum(x['input_reserved_bytes']*2+8192*8 for x in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'four synthetic focus v2 fixtures' if mode=='calibration' else 'one changed focus v2 row1200 only; no dataset or training acceptance'}

def validate_response(case,message):
    value=v2.validate(case['validation']['packet'],case['body'],message)
    if case['validation']['kind']=='judge_approval_focus_v2_calibration':
        if value['verdict']!=case['validation']['expected_local_only']:raise ValueError('focus v2 semantic calibration mismatch')
        eid=case['validation']['required_evidence_id']
        if eid and eid not in value['evidence_refs']:raise ValueError('focus v2 original evidence not cited')
    elif value['verdict']!='acceptable':raise SemanticSourceReviewRequired('focus v2 result needs source adjudication')
    return value
