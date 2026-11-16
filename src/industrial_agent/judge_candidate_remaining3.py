"""Three fixed unattempted stratified candidate samples, serial and bounded."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v4 as protocol
from .spending import SpendingBlocked
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/candidate_remaining3_20261109'
OLD=ROOT/'artifacts/industrial/candidate_action_audit_20261109'
PRIOR=ROOT/'artifacts/industrial/row1072_16k_20261109'
PREP=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109/prepared_nonfinish_v4'
CAND=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105'
ROWS=(218,249,1013)

def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inv.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('source audit evidence changed')
    old=json.loads((OLD/'receipt_verified_summary.json').read_text());partial=json.loads((OLD/'partial_review_evidence.json').read_text());proof=json.loads((PRIOR/'one_case_evidence.json').read_text());latest=json.loads((PRIOR/'receipt_verified_summary.json').read_text());audit=json.loads((BASE/'source_audit.json').read_text());oldplan=json.loads((OLD/'calibration/plan.json').read_text())
    if old['paid_attempts']!=10 or old['rows'][-1]['row']!=1072 or old['rows'][-1]['finish_reason']!='length' or partial['unsent_rows']!=list(ROWS) or not proof['sample_review_passed'] or not latest['rows'][0]['case_passed'] or audit['rows']!=list(ROWS) or not audit['all_source_binding_valid'] or not audit['no_prior_responses'] or not audit['all_under_input_cap']:raise SpendingBlocked('prior stop, review or source audit mismatch')
    data=(CAND/'sft_data/train.jsonl').read_bytes();rows=[json.loads(x) for x in data.splitlines()];manifest=json.loads((CAND/'sampling_manifest_candidate.json').read_text());samples={x['candidate_row_0based']:x for x in manifest['samples']}
    if hashlib.sha256(data).hexdigest()!=manifest['candidate_data_sha256'] or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('candidate or route mismatch')
    cases=[]
    for i in ROWS:
        r=rows[i];m=samples[i];d=PREP/('row_'+str(i));packet=protocol.build_packet(r,i);request=protocol.render_request(packet);body=request['body'];n=request['input_reserved_bytes'];priorcase=next(c for c in oldplan['cases'] if c['case_id']=='candidate_v4_row_'+str(i))
        if (m['requires_new_judge_call'] is not True or r['sample_hash']!=m['sample_hash'] or packet!=json.loads((d/'packet.json').read_text()) or request!=json.loads((d/'request.json').read_text()) or request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or sha(body)!=priorcase['body_sha256'] or priorcase['case_id'] in {x['case_id'] for x in old['rows']}):raise SpendingBlocked('sample scope, source or duplicate mismatch')
        cases.append({'case_id':'remaining_v4_row_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_candidate_remaining3','name':str(i),'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_candidate_remaining3','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'source_audit_sha256':hashlib.sha256((BASE/'source_audit.json').read_bytes()).hexdigest(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':3,'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'three previously unsent candidate samples only; no dataset or training acceptance'}

def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!='acceptable':raise SemanticSourceReviewRequired('non-acceptable result requires source adjudication')
    return value
