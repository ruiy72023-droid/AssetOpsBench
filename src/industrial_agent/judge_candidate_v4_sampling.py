"""Bounded, grouped review of preselected candidate samples, no business actions."""
import hashlib,json
from pathlib import Path
from . import judge_nonfinish_protocol_v4 as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/candidate_action_audit_20261109'
PREP=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109/prepared_nonfinish_v4'
CAND=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105'
PRIOR=ROOT/'artifacts/industrial/nonfinish_v4_crossversion_20261109'
# Deterministic original stratified sample only; row 1225 already has DeepSeek v1 review.
ROWS=(328,158,373,710,577,296,1133,1147,346,1072,218,249,1013)

class SemanticSourceReviewRequired(ValueError):
    """A valid uncertain/error decision requires independent source review."""

def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    from .judge_nonfinish_v4_probe import verify_prior
    verify_prior();cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for path,digest in inv.items():
        if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=digest:raise SpendingBlocked('audit or sample evidence changed')
    audit=json.loads((BASE/'offline_audit.json').read_text());cross=json.loads((PRIOR/'calibration_receipt_verified_summary.json').read_text());reuse=json.loads((PRIOR/'offline_reuse.json').read_text())
    if not cross.get('handoff_positive_negative_passed') or len(reuse['results'])!=5 or not audit['source_confirmed_bad_93_all_excluded'] or not audit['uncertain_all_excluded']:raise SpendingBlocked('missing calibration or source evidence')
    data=(CAND/'sft_data/train.jsonl').read_bytes();rows=[json.loads(x) for x in data.splitlines()];manifest=json.loads((CAND/'sampling_manifest_candidate.json').read_text());samples={x['candidate_row_0based']:x for x in manifest['samples']};audited={x['row']:x for x in audit['samples']}
    if hashlib.sha256(data).hexdigest()!=audit['candidate_sha256'] or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('candidate or model mismatch')
    eligible={x['row'] for x in audit['samples'] if not x['prior_old_judge_reuse'] and not x.get('isolated') and x['action']!='finish'}-{1225}
    if set(ROWS)!=eligible or len(ROWS)!=len(eligible):raise SpendingBlocked('sample selection mismatch')
    cases=[]
    for i in ROWS:
        r=rows[i];m=samples[i];a=audited[i];d=PREP/('row_'+str(i));packet=protocol.build_packet(r,i);request=protocol.render_request(packet);n=request['input_reserved_bytes'];body=request['body']
        if m['requires_new_judge_call'] is not True or r['sample_hash']!=m['sample_hash'] or a['isolated'] or packet!=json.loads((d/'packet.json').read_text()) or request!=json.loads((d/'request.json').read_text()) or request['status']!='prepared_offline' or n>cfg['max_input_bytes'] or body['max_tokens']!=8192 or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('sample changed or over limit')
        cases.append({'case_id':'candidate_v4_row_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_candidate_v4_sampling','name':str(i),'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_candidate_v4_sampling','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'offline_audit_sha256':hashlib.sha256((BASE/'offline_audit.json').read_bytes()).hexdigest(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'13 original selected non-isolated candidate samples, grouped by action; stop on uncertain/error for local source adjudication; not dataset or training acceptance'}

def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content']);value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!='acceptable':raise SemanticSourceReviewRequired('non-acceptable result needs source adjudication')
    return value
