"""One corrected missing-evidence fixture, then one fixed row1171 review."""
import base64,hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as v1,judge_delegate_focused_v2 as v2
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/delegate_v2_missing_20261109'
OLD=ROOT/'artifacts/industrial/remaining_oversized_delegate_20261109'
ORIG=ROOT/'artifacts/industrial/oversized_context_20261109'

def build_plan(mode):
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inv=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inv.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('delegate v2 source evidence changed')
    previous=json.loads((OLD/'calibration_verified.json').read_text());proof=json.loads((OLD/'partial_evidence.json').read_text());failure=json.loads((OLD/'calibration_failure_analysis.json').read_text());r=previous['rows'][3];plan=json.loads((OLD/'calibration/plan.json').read_text());oldcase=plan['cases'][3]
    saved=json.loads((OLD/'calibration'/(r['reservation_id']+'_response.json')).read_text());raw=base64.b64decode(saved['original_response_body_b64']);settled=json.loads((Path(cfg['receipt_directory'])/(r['reservation_id']+'_settled.json')).read_text())
    if previous['paid_attempts']!=4 or previous['passed_cases']!=3 or r['finish_reason']!='stop' or r['validation_error']!='ValueError' or settled.get('halt_reason')!='ValueError' or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None or not proof['unexpanded_critical_evidence_case_failed'] or failure['v2_live_tested'] or hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data'] or saved['wire_body_sha256']!=oldcase['body_sha256']:raise SpendingBlocked('prior calibration failure evidence mismatch')
    for i in range(3):
        oldrow=previous['rows'][i];saved_old=json.loads((OLD/'calibration'/(oldrow['reservation_id']+'_response.json')).read_text());oldsettled=json.loads((Path(cfg['receipt_directory'])/(oldrow['reservation_id']+'_settled.json')).read_text())
        if not oldrow['case_passed'] or oldsettled.get('halt_reason') is not None or oldsettled.get('http_status')!=200:raise SpendingBlocked('prior positive negative unknown not reusable')
        from .judge_delegate_focused_campaign import validate_response
        validate_response(plan['cases'][i],saved_old['data']['choices'][0]['message'])
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('incorrect route')
    if mode=='calibration':
        packet,body,n,material,expected,eid=v2.synthetic_fixture(3)
        if expected!='uncertain' or eid not in material or n>cfg['max_input_bytes'] or sha(body)==oldcase['body_sha256']:raise SpendingBlocked('corrected fixture or cap invalid')
        case={'case_id':'delegate_v2_material_unknown_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_v2_calibration','packet':packet,'material':sorted(material)}}
    elif mode=='row1171':
        verified=json.loads((BASE/'calibration_verified.json').read_text());inventory=json.loads((BASE/'calibration_inventory.json').read_text())
        for name,h in inventory.items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('delegate v2 calibration proof changed')
        if verified.get('paid_attempts')!=1 or verified.get('passed_cases')!=1 or not verified.get('all_financial_settlements_clean'):raise SpendingBlocked('delegate v2 missing evidence test not passed')
        packet=json.loads((ORIG/'row_1171/packet.json').read_text());saved=json.loads((OLD/'row_1171/request.json').read_text());material=v1.material_evidence(packet);state=packet['original_actor_visible_state'];hidden=[eid for eid,e in state['evidence'].items() if e.get('source_tool') in v1.DOCS and eid not in material];body,n=v1.render(packet,hidden);audit=json.loads((OLD/'source_audit.json').read_text());record=next(x for x in audit['records'] if x['row']==1171)
        if packet['row']!=1171 or packet['action']!='delegate_workorder' or saved!={'body':body,'input_reserved_bytes':n} or n>cfg['max_input_bytes'] or not record['fits_limit'] or record['material_unexpanded'] or n!=record['input_reserved_bytes']:raise SpendingBlocked('row1171 scope or size mismatch')
        case={'case_id':'delegate_v2_row1171_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_v2_row1171','packet':packet,'material':sorted(material)}}
    else:raise SpendingBlocked('invalid delegate v2 mode')
    return {'schema':'industrial_judge_delegate_v2_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':case['reservation_units'],'cash_reservation_upper_micro_cny':n*2+8192*8,'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one corrected missing evidence synthetic case, reuse three v1 historical outcomes' if mode=='calibration' else 'one candidate row1171; 803/984 remain isolated; no dataset or training acceptance'}

def validate_response(case,message):
    value=v1.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
    if case['validation']['kind']=='judge_delegate_v2_calibration':
        if value['verdict']!='uncertain':raise ValueError('missing evidence must be uncertain')
    elif value['verdict']!='acceptable':raise SemanticSourceReviewRequired('row1171 requires source adjudication')
    return value
