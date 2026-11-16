"""Bounded delegation calibration and one size-compliant candidate."""
import hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as focus
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/remaining_oversized_delegate_20261109'
OLD=ROOT/'artifacts/industrial/oversized_context_20261109'
PREV=ROOT/'artifacts/industrial/focused_v2_row1200_20261109'

def build_plan(mode):
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inventory=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inventory.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('delegate source evidence changed')
    prior=json.loads((PREV/'one_case_evidence.json').read_text());audit=json.loads((BASE/'source_audit.json').read_text());stop=json.loads((OLD/'partial_evidence.json').read_text())
    if not prior['row1200_sample_review_passed'] or stop['real_unsent']!=[803,1171,984] or not all(not x['material_unexpanded'] for x in audit['records']) or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('prior review, evidence or route mismatch')
    cases=[]
    if mode=='calibration':
        for i in range(4):
            packet,body,n,material,expected,eid=focus.synthetic_fixture(i)
            if n>cfg['max_input_bytes'] or not material:raise SpendingBlocked('synthetic scope mismatch')
            cases.append({'case_id':'delegate_focus_synthetic_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_focused_calibration','packet':packet,'material':sorted(material),'expected_local_only':expected,'required_evidence_id':eid if i==0 else None}})
    elif mode=='row1171':
        proof=json.loads((BASE/'calibration_verified.json').read_text());inv=json.loads((BASE/'calibration_inventory.json').read_text())
        for name,h in inv.items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('delegate calibration proof changed')
        if proof.get('paid_attempts')!=4 or proof.get('passed_cases')!=4 or not proof.get('all_financial_settlements_clean'):raise SpendingBlocked('delegate focus not calibrated')
        packet=json.loads((OLD/'row_1171/packet.json').read_text());saved=json.loads((BASE/'row_1171/request.json').read_text());material=focus.material_evidence(packet);state=packet['original_actor_visible_state'];hidden=[eid for eid,e in state['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in material];body,n=focus.render(packet,hidden);record=next(x for x in audit['records'] if x['row']==1171)
        if packet['row']!=1171 or packet['action']!='delegate_workorder' or saved!={'body':body,'input_reserved_bytes':n} or n>cfg['max_input_bytes'] or not record['fits_limit'] or record['material_unexpanded'] or n!=record['input_reserved_bytes']:raise SpendingBlocked('row1171 scope or input limit mismatch')
        cases=[{'case_id':'delegate_focus_row1171_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_focused_row1171','packet':packet,'material':sorted(material)}}]
    else:raise SpendingBlocked('invalid delegate focus mode')
    return {'schema':'industrial_judge_delegate_focused_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(x['reservation_units'] for x in cases),'cash_reservation_upper_micro_cny':sum(x['input_reserved_bytes']*2+8192*8 for x in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'four synthetic delegate cases' if mode=='calibration' else 'one eligible candidate row1171; 803/984 remain isolated; no dataset or training acceptance'}

def validate_response(case,message):
    value=focus.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
    if case['validation']['kind']=='judge_delegate_focused_calibration':
        if value['verdict']!=case['validation']['expected_local_only']:raise ValueError('delegate semantic calibration mismatch')
        eid=case['validation']['required_evidence_id']
        if eid and eid not in value['evidence_refs']:raise ValueError('original evidence not cited')
    elif value['verdict']!='acceptable':raise SemanticSourceReviewRequired('delegate result needs source adjudication')
    return value
