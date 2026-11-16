"""One fixed v2 candidate row 873 review; no general size exception."""
import hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as focus
from .judge_delegate_80k_row984 import _verify_calibration
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109'
def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot(); prior=_verify_calibration(cfg)
    candidate=(BASE/'sft_data/train.jsonl').read_bytes()
    if hashlib.sha256(candidate).hexdigest()!='f2204fb48499250980cea6bd3d9b0d67a4fa0791da8a5826714c7112a2e0e0da':raise SpendingBlocked('candidate changed')
    row=json.loads(candidate.splitlines()[873]); packet=json.loads((BASE/'replacement_sample_pending/packet.json').read_text()); saved=json.loads((BASE/'replacement_sample_pending/request_offline.json').read_text()); binding=json.loads((BASE/'replacement_sample_pending/source_binding.json').read_text())
    from . import judge_nonfinish_protocol_v4 as protocol
    if protocol.build_packet(row,873)!=packet or row['sample_hash']!=binding['sample_hash'] or binding['source_row']!=962:raise SpendingBlocked('source binding mismatch')
    trace=Path(row['source_trace']); events=[json.loads(x) for x in trace.read_text().splitlines()]; matches=[x for x in events if x.get('messages')==row['messages']]
    if len(matches)!=1:raise SpendingBlocked('trace actor input mismatch')
    state=packet['original_actor_visible_state']; nodes={n['id']:n for n in state['plan_nodes']}
    if any(nodes.get('expert:'+k,{}).get('status')!='ready' for k in ('knowledge','monitoring')):raise SpendingBlocked('upstream dependency unresolved')
    material=focus.material_evidence(packet);hidden=[eid for eid,e in state['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in material];body,n=focus.render(packet,hidden)
    if saved!={'body':body,'input_reserved_bytes':n} or n!=71853 or not 64000<n<=80000 or packet['action']!='delegate_workorder' or body['max_tokens']!=8192 or MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('fixed scope mismatch')
    case={'case_id':'candidate_v2_row873_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_80k_row873_v2','packet':packet,'material':sorted(material)}}
    return {'schema':'industrial_judge_delegate_80k_row873_v2','api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'reused_calibration':prior,'candidate_sha256':hashlib.sha256(candidate).hexdigest(),'source_trace_sha256':hashlib.sha256(trace.read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':n+8192,'cash_reservation_upper_micro_cny':n*2+8192*8,'max_input_bytes_exception':80000,'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one candidate v2 row873 only; independent source review required; no dataset or training acceptance'}
def validate_response(case,message):
    value=focus.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
    if value['verdict']!='acceptable':raise SemanticSourceReviewRequired('row873 requires source adjudication')
    return value
