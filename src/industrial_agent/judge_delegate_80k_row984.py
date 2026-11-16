"""One explicitly scoped 80K-input exception for candidate row984."""
import base64,hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as focus
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/delegate_80k_20261109'
PRIOR=ROOT/'artifacts/industrial/remaining_oversized_delegate_20261109'
FIXED=ROOT/'artifacts/industrial/delegate_v2_missing_20261109'
ORIG=ROOT/'artifacts/industrial/oversized_context_20261109'

def _verify_calibration(cfg):
    from .judge_delegate_focused_campaign import validate_response as verify_v1
    from .judge_delegate_v2_campaign import validate_response as verify_v2
    from .judge_stages import contract
    oldsummary=json.loads((PRIOR/'calibration_verified.json').read_text());oldplan=json.loads((PRIOR/'calibration/plan.json').read_text());newsummary=json.loads((FIXED/'calibration_verified.json').read_text());newplan=json.loads((FIXED/'calibration/plan.json').read_text());
    prior_code=json.loads((PRIOR/'executed_source_inventory.json').read_text());focus_path=ROOT/'src/industrial_agent/judge_delegate_focused_v1.py'
    if hashlib.sha256(focus_path.read_bytes()).hexdigest()!=prior_code.get(str(focus_path.relative_to(ROOT))) or oldplan.get('stage_contract')!=contract() or newplan.get('stage_contract')!=contract():raise SpendingBlocked('calibration prompt or provider contract changed')
    if oldsummary.get('paid_attempts')!=4 or oldsummary.get('passed_cases')!=3 or newsummary.get('paid_attempts')!=1 or newsummary.get('passed_cases')!=1 or not newsummary.get('all_financial_settlements_clean'):raise SpendingBlocked('required calibrated results missing')
    proofs=[]
    for folder,row,case,validator in [(PRIOR,oldsummary['rows'][i],oldplan['cases'][i],verify_v1) for i in range(3)]+[(FIXED,newsummary['rows'][0],newplan['cases'][0],verify_v2)]:
        saved=json.loads((folder/'calibration'/(row['reservation_id']+'_response.json')).read_text());settled=json.loads((Path(cfg['receipt_directory'])/(row['reservation_id']+'_settled.json')).read_text());raw=base64.b64decode(saved['original_response_body_b64']);data=saved['data']
        if not row['case_passed'] or hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=data or saved['wire_body_sha256']!=case['body_sha256'] or saved['actual_request_url']!='https://api.deepseek.com/chat/completions' or data.get('model')!='deepseek-flash' or data['choices'][0]['finish_reason']!='stop' or settled.get('http_status')!=200 or settled.get('halt_reason') is not None or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None:raise SpendingBlocked('retained calibration proof invalid')
        validator(case,data['choices'][0]['message']);proofs.append({'case_id':case['case_id'],'response_sha256':hashlib.sha256(raw).hexdigest()})
    return proofs

def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inv.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('80K source evidence changed')
    prior=_verify_calibration(cfg);audit=json.loads((BASE/'source_audit.json').read_text());r803=next(x for x in audit['records'] if x['row']==803);r984=next(x for x in audit['records'] if x['row']==984)
    if r803['source_disposition']!='hold_unresolved_stale_dependency' or r984['source_disposition']!='eligible_for_separate_blind_judge_review' or not audit['future_state_is_never_judge_input'] or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('source findings or route mismatch')
    packet=json.loads((ORIG/'row_984/packet.json').read_text());saved=json.loads((PRIOR/'row_984/request.json').read_text());material=focus.material_evidence(packet);state=packet['original_actor_visible_state'];hidden=[eid for eid,e in state['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in material];body,n=focus.render(packet,hidden);old_audit=json.loads((PRIOR/'source_audit.json').read_text());rec=next(x for x in old_audit['records'] if x['row']==984)
    if packet['row']!=984 or packet['action']!='delegate_workorder' or saved!={'body':body,'input_reserved_bytes':n} or n!=r984['input_bytes'] or n!=rec['input_reserved_bytes'] or not 64000<n<=80000 or rec['material_unexpanded'] or body['max_tokens']!=8192 or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max':raise SpendingBlocked('80K exception scope mismatch')
    case={'case_id':'delegate_80k_row984_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_80k_row984','packet':packet,'material':sorted(material)}}
    return {'schema':'industrial_judge_delegate_80k_row984','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'reused_calibration':prior,'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':n+8192,'cash_reservation_upper_micro_cny':n*2+8192*8,'max_input_bytes_exception':80000,'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one exact row984 only; 803 remains isolated pending stale-dependency review; no dataset or training acceptance'}

def validate_response(case,message):
    value=focus.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
    if value['verdict']!='acceptable':raise SemanticSourceReviewRequired('row984 requires source adjudication')
    return value
