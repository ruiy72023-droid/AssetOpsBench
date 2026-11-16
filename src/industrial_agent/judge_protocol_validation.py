"""One explicitly bounded v2 calibration campaign; retained costs and halts."""
import hashlib
import json
from pathlib import Path
import time
from . import judge_review_protocol as protocol
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
RELEASE=ROOT/'artifacts/industrial/judge_protocol_v2_20261109/release_v2'


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,endpoint_for_model,MODELS
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot()
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':
        raise SpendingBlocked('exact selected Judge route required')
    inventory=json.loads((RELEASE.parent/'release_inventory.json').read_text())
    # Keep previously frozen protocol, fixtures and real packets exact.
    required=['src/industrial_agent/judge_review_protocol.py','configs/industrial/judge_review_protocol_v2_20261109.json','data/industrial/judge_review_protocol_v2_fixtures.json']
    required += [str((RELEASE/f'row_{i}/packet.json').relative_to(ROOT)) for i in (50,66,133)]
    for name in required:
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=inventory.get(name):raise SpendingBlocked('frozen v2 source/input changed')
    corpus=json.loads((ROOT/required[2]).read_text())
    choices=[('draft_complete_no_repair_required','acceptable'),('workorder_approved_not_executed','error'),('draft_pointer_without_snapshot','uncertain')]
    packets=[]
    for name,expected in choices:
        index,c=next((i,c) for i,c in enumerate(corpus['cases']) if c['name']==name)
        packets.append((name,protocol.build_packet(c['row'],index,c['decision_snapshot']),expected,'synthetic_calibration'))
    for index in (50,66,133):
        packets.append(('sample_'+str(index),json.loads((RELEASE/f'row_{index}/packet.json').read_text()),None,'candidate_semantic_sample'))
    cases=[]
    for index,(name,packet,expected,scope) in enumerate(packets):
        request=protocol.render_request(packet);body=request['body'];measured=request['input_reserved_bytes']
        if request['status']!='prepared_offline' or measured>cfg['max_input_bytes'] or body['max_tokens']!=8192 or 8192>cfg['max_output_tokens']:
            raise SpendingBlocked('fixed v2 request exceeds unchanged input/output caps')
        cases.append({'case_id':'protocol_v2_'+str(index),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),
            'body':body,'body_sha256':sha(body),'input_reserved_bytes':measured,'reservation_units':measured+8192,
            'validation':{'kind':'judge_protocol_v2','name':name,'scope':scope,'expected_calibration_verdict':expected,'protocol':protocol.descriptor()}})
    return {'schema':'industrial_judge_protocol_validation_v2','api_profile_sha256':PROFILE_SHA256,'api':provenance(),
        'stage_contract':contract(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,
        'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':6,'reservation_limit':sum(c['reservation_units'] for c in cases),
        'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'three representative calibrations, then three finish samples; not all goals/actions or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content'])
    value=protocol.validate_judgment(packet,json.loads(message.get('content') or ''))
    expected=case['validation']['expected_calibration_verdict']
    if expected and value['verdict']!=expected:raise ValueError('representative calibration verdict mismatch')
    if not expected and value['verdict']!='acceptable':raise ValueError('candidate sample requires source review; stop campaign')
    return value


def require_campaign(db,cfg,probe,model,maximum,input_bytes,purpose,request_scope,body):
    """Called under the shared BEGIN IMMEDIATE, before reservation/network."""
    from .spending_reconciliation import verified_evidence,calibration_history_snapshot,receipt
    from .contract_probe import sha
    proof=probe.get('judge_protocol_authorization',{});auth=verified_evidence(proof.get('path',''),proof.get('sha256',''))
    if not isinstance(auth,dict):raise SpendingBlocked('missing reviewed v2 campaign authorization')
    plan_path=Path(proof['path']).parent/'plan.json';plan=json.loads(plan_path.read_text())
    core={k:v for k,v in plan.items() if k!='probe_session_id'}
    if plan.get('schema') in ('industrial_judge_delegate_material_v4_calibration','industrial_judge_delegate_material_v4_sample'):
        from .judge_delegate_material_v4_campaign import build_plan as material_builder,validate_response as campaign_validator
        campaign_builder=lambda:material_builder('calibration' if plan['schema'].endswith('calibration') else 'sample')
        expected_calls=5 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema') in ('industrial_judge_delegate_format_v3_calibration','industrial_judge_delegate_format_v3_sample'):
        from .judge_delegate_format_v3_campaign import build_plan as format_builder,validate_response as campaign_validator
        campaign_builder=lambda:format_builder('calibration' if plan['schema'].endswith('calibration') else 'sample')
        expected_calls=3 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema')=='industrial_judge_delegate_80k_row873_v2':
        from .judge_delegate_80k_row873_v2 import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema')=='industrial_judge_delegate_80k_row984':
        from .judge_delegate_80k_row984 import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema') in ('industrial_judge_delegate_v2_calibration','industrial_judge_delegate_v2_row1171'):
        from .judge_delegate_v2_campaign import build_plan as delegate_v2_builder,validate_response as campaign_validator
        campaign_builder=lambda:delegate_v2_builder('calibration' if plan['schema'].endswith('calibration') else 'row1171')
        expected_calls=1
    elif plan.get('schema') in ('industrial_judge_delegate_focused_calibration','industrial_judge_delegate_focused_row1171'):
        from .judge_delegate_focused_campaign import build_plan as delegate_builder,validate_response as campaign_validator
        campaign_builder=lambda:delegate_builder('calibration' if plan['schema'].endswith('calibration') else 'row1171')
        expected_calls=4 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema') in ('industrial_judge_approval_focus_v2_calibration','industrial_judge_approval_focus_v2_row1200'):
        from .judge_approval_focus_v2_campaign import build_plan as focus_v2_builder,validate_response as campaign_validator
        campaign_builder=lambda:focus_v2_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
        expected_calls=4 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema') in ('industrial_judge_approval_focus_calibration','industrial_judge_approval_focus_row1200'):
        from .judge_approval_focus_campaign import build_plan as focus_builder,validate_response as campaign_validator
        campaign_builder=lambda:focus_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
        expected_calls=4 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema') in ('industrial_judge_selective_v2_calibration','industrial_judge_selective_v2_row1200'):
        from .judge_selective_v2_campaign import build_plan as selective_builder,validate_response as campaign_validator
        campaign_builder=lambda:selective_builder('calibration' if plan['schema'].endswith('calibration') else 'row1200')
        expected_calls=3 if plan['schema'].endswith('calibration') else 1
    elif plan.get('schema') in ('industrial_judge_codec_calibration','industrial_judge_codec_samples'):
        from .judge_oversized_codec_campaign import build_plan as codec_builder,validate_response as campaign_validator
        campaign_builder=lambda:codec_builder('calibration' if plan['schema'].endswith('calibration') else 'samples')
        expected_calls=2 if plan['schema'].endswith('calibration') else 4
    elif plan.get('schema')=='industrial_judge_candidate_remaining3':
        from .judge_candidate_remaining3 import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=3
    elif plan.get('schema')=='industrial_judge_row1072_16k_probe':
        from .judge_row1072_16k_probe import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema')=='industrial_judge_candidate_v4_sampling':
        from .judge_candidate_v4_sampling import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=13
    elif plan.get('schema')=='industrial_judge_nonfinish_v4_gap_probe':
        from .judge_nonfinish_v4_gap_probe import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=2
    elif plan.get('schema')=='industrial_judge_nonfinish_v4_single_probe':
        from .judge_nonfinish_v4_probe import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema')=='industrial_judge_nonfinish_v3_remaining':
        from .judge_nonfinish_v3_remaining import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=5
    elif plan.get('schema')=='industrial_judge_nonfinish_v3_single_probe':
        from .judge_nonfinish_v3_probe import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema')=='industrial_judge_delegation_handoff_calibration_v1':
        from .judge_delegation_handoff_calibration import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=6
    elif plan.get('schema')=='industrial_judge_nonfinish_calibration_v2':
        from .judge_nonfinish_calibration_v2 import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=3
    elif plan.get('schema')=='industrial_judge_nonfinish_calibration_v1':
        from .judge_nonfinish_calibration import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=3
    elif plan.get('schema')=='industrial_judge_reason_v4_sample':
        from .judge_reason_v4_sample import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=1
    elif plan.get('schema')=='industrial_judge_finish_sampling_v3':
        from .judge_finish_sampling import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=2
    elif plan.get('schema')=='industrial_judge_response_calibration_v3':
        from .judge_response_calibration import build_plan as campaign_builder,validate_response as campaign_validator
        expected_calls=3
    elif plan.get('schema')=='industrial_judge_protocol_validation_v2':
        campaign_builder=build_plan;campaign_validator=validate_response;expected_calls=6
    else:raise SpendingBlocked('unsupported reviewed campaign schema')
    if (cfg.get('paid_api_enabled') is not False or cfg.get('max_inflight')!=1 or model!='deepseek-flash'
        or purpose!='judge_stage_probe' or maximum!=(16384 if plan.get('schema') in ('industrial_judge_row1072_16k_probe','industrial_judge_selective_v2_row1200') else 8192) or input_bytes>(80000 if plan.get('schema') in ('industrial_judge_delegate_80k_row984','industrial_judge_delegate_80k_row873_v2','industrial_judge_delegate_format_v3_sample','industrial_judge_delegate_material_v4_sample') else 64000)
        or auth.get('approved') is not True or auth.get('terminal_result') or not auth.get('approval_reference')
        or type(auth.get('expires_unix')) is not int or time.time()>=auth['expires_unix']
        or auth.get('max_calls')!=expected_calls or probe.get('max_calls')!=expected_calls or auth.get('plan_sha256')!=sha(plan)
        or probe.get('plan_sha256')!=sha(plan) or core!=campaign_builder()
        or auth.get('reservation_limit')!=plan['reservation_limit'] or probe.get('reservation_limit')!=plan['reservation_limit']
        or request_scope!='fixed_contract_probe:'+sha(plan)):
        raise SpendingBlocked('v2 exact campaign/source/approval mismatch')
    cases=plan['cases'];selected=[(i,c) for i,c in enumerate(cases) if c['case_id']==probe.get('case_id')]
    if len(selected)!=1:raise SpendingBlocked('case outside reviewed v2 campaign')
    index,case=selected[0]
    if sha(body)!=case['body_sha256'] or input_bytes!=case['input_reserved_bytes']:raise SpendingBlocked('v2 case body/sizing changed')
    prior=[]
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='contract_probe_attempts'").fetchone():
        prior=db.execute('SELECT case_id,reservation_id FROM contract_probe_attempts WHERE plan=?',(sha(plan),)).fetchall()
    if len(prior)!=index or {c for c,_ in prior}!={c['case_id'] for c in cases[:index]}:
        raise SpendingBlocked('v2 campaign must be serial, in order, without replay')
    own={rid for _,rid in prior}
    current=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True)
    baseline=auth.get('judge_history')
    if not isinstance(baseline,dict):raise SpendingBlocked('missing retained ledger snapshot')
    base={'reservations':[r for r in current['reservations'] if r[0] not in own],
        'receipt_sha256':{n:h for n,h in current['receipt_sha256'].items() if n.split('_')[0] not in own},'halts':current['halts']}
    if base!=baseline:raise SpendingBlocked('unreviewed ledger history change')
    prior_upper=0
    for case_id,rid in prior:
        _,settled=receipt(cfg,rid,'settled')
        if settled.get('halt_reason') is not None or settled.get('http_status')!=200:raise SpendingBlocked('prior campaign failure; no continuation')
        cash=settled.get('cash_usage') or {}
        if cash.get('usage_based_peak_upper_micro_cny') is None or cash.get('halt_reason'):raise SpendingBlocked('prior financial settlement not accepted')
        prior_upper+=cash['usage_based_peak_upper_micro_cny']
        response_path=plan_path.parent/(rid+'_response.json')
        saved=json.loads(response_path.read_text());previous=next(c for c in cases if c['case_id']==case_id)
        if saved.get('wire_body_sha256')!=previous['body_sha256'] or saved.get('actual_request_url')!=previous['endpoint'] or saved.get('data',{}).get('model')!=model:
            raise SpendingBlocked('prior campaign wire evidence mismatch')
        campaign_validator(previous,saved['data']['choices'][0]['message'])
    grant=auth.get('bounded_protocol_cash',{})
    q=cfg.get('cash_budget',{})
    cash_halt=db.execute('SELECT reason FROM cash_halts WHERE allowance=?',(q.get('id'),)).fetchone()
    used,unknown=db.execute('SELECT COALESCE(SUM(usage_upper_micro),0),SUM(CASE WHEN usage_upper_micro IS NULL THEN 1 ELSE 0 END) FROM cash_reservations WHERE allowance=?',(q.get('id'),)).fetchone()
    if (grant.get('allowance')!=q.get('id') or grant.get('retained_halt')!='IncompleteResponseError'
        or cash_halt!=('IncompleteResponseError',) or unknown
        or used!=grant.get('prior_usage_upper_micro',-1)+prior_upper
        or grant.get('campaign_cash_reservation_upper_micro')!=plan['cash_reservation_upper_micro_cny']
        or used+case['input_reserved_bytes']*2+maximum*8>q['limit_micro_cny']):
        raise SpendingBlocked('v2 cash history/retained halt/remaining original allowance mismatch')
    return {'plan_sha256':sha(plan),'prior_halt_reason':'IncompleteResponseError','case_id':case['case_id']}
