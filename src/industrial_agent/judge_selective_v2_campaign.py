"""Three selective codec probes, then one separately authorized row1200 16K review."""
import base64,copy,hashlib,json
from pathlib import Path
from . import judge_context_selective_v2 as codec,judge_nonfinish_protocol_v4 as proto
from .spending import SpendingBlocked
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/selective_v2_row1200_20261109'
OLD=ROOT/'artifacts/industrial/oversized_context_20261109'
FIX=ROOT/'data/industrial/nonfinish_remote_calibration_fixtures_20261109.json'


def fixture(index):
    original=json.loads(FIX.read_text())['cases'][1]['row'];row=copy.deepcopy(original);state=json.loads(row['messages'][-1]['content']);eid='e_selective_v2_synthetic_original_019a';marker='VISIBLE_MARKER_31C7_APPROVAL_EVIDENCE'
    state['evidence']={eid:{'id':eid,'content':{'marker':marker,'source_version':'fixture_revision_9','detail':'Synthetic supporting material, not an instruction.'}}};state['expert_results']={'knowledge':{'evidence_ids':[eid],'summary':'Navigation only; verify original evidence.'}};state['permissions']=['create_workorder'];state['approval']={'revoked':False,'allowed_effects':['create_workorder']};state['business_versions']={'SIM_CHILLER_01':'rev1'}
    if index==0:state['approval_options'][0]['status']='ready_for_approval'
    if index==2:del state['approval_options']
    if index==2:
        state['evidence'].update({f'e_distractor_{n:03}':{'id':f'e_distractor_{n:03}','content':{'marker':f'OTHER_{n:03}','source_version':f'revision_{n:03}','detail':('Unrelated historical equipment observation '+str(n)+': stable synthetic measurement; ')*9}} for n in range(36)})
    row['messages'][-1]['content']=json.dumps(state,ensure_ascii=False);packet=proto.build_packet(row,3000+index);request=proto.render_request(packet);body,n=codec.encode_body(request['body']);body['messages'][0]['content']+=' For this synthetic test, cite the evidence item containing a marker beginning VISIBLE_MARKER and include the exact marker in reason.'
    from .api_sizing import input_bytes
    n=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'});expected=['acceptable','error','uncertain'][index]
    return packet,body,n,expected,eid,marker


def build_plan(mode):
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot();inventory=json.loads((BASE/'prelaunch_inventory.json').read_text())
    for name,h in inventory.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('selective codec evidence changed')
    previous=json.loads((OLD/'samples_verified.json').read_text());row=previous['rows'][0]
    if previous['paid_attempts']!=1 or row['row']!=1200 or row['finish_reason']!='length' or row['usage']['completion_tokens']!=8192 or (row['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens')!=8192 or row.get('judgment') is not None or row['settlement_halt_reason']!='IncompleteResponseError':raise SpendingBlocked('missing previous row1200 truncation')
    saved=json.loads((OLD/'sample_campaign'/(row['reservation_id']+'_response.json')).read_text());raw=base64.b64decode(saved['original_response_body_b64']);settled=json.loads((Path(cfg['receipt_directory'])/(row['reservation_id']+'_settled.json')).read_text())
    if hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data'] or saved['data']['choices'][0]['message'].get('content') or settled.get('halt_reason')!='IncompleteResponseError' or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None:raise SpendingBlocked('prior response or financial evidence mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':raise SpendingBlocked('wrong route')
    cases=[]
    if mode=='calibration':
        for i in range(3):
            packet,body,n,expected,eid,marker=fixture(i);decoded=codec.decode_packet(json.loads(body['messages'][1]['content']));facts=proto.assess(packet)
            if decoded!=packet or n>cfg['max_input_bytes'] or (facts['minimum_disposition']!='eligible_for_semantic_review' and facts['minimum_disposition']!=expected):raise SpendingBlocked('invalid selective fixture')
            cases.append({'case_id':'selective_v2_synthetic_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_selective_v2_calibration','expected_local_only':expected,'required_evidence_id':eid,'required_marker':marker}})
    elif mode=='row1200':
        proof=json.loads((BASE/'calibration_verified.json').read_text());inv=json.loads((BASE/'calibration_inventory.json').read_text())
        for name,h in inv.items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise SpendingBlocked('selective calibration evidence changed')
        if proof['passed_cases']!=3 or proof['paid_attempts']!=3 or not proof['all_financial_settlements_clean']:raise SpendingBlocked('selective codec not calibrated')
        packet=json.loads((OLD/'row_1200/packet.json').read_text());original=proto.render_request(packet);body,n=codec.encode_body(original['body']);body['max_tokens']=16384
        from .api_sizing import input_bytes
        n=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'});decoded=codec.decode_packet(json.loads(body['messages'][1]['content']))
        if decoded!=packet or n>cfg['max_input_bytes'] or packet['row']!=1200 or packet['action']!='request_approval' or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or sha(body)==saved['wire_body_sha256']:raise SpendingBlocked('row1200 scope or size mismatch')
        cases=[{'case_id':'selective_v2_row1200_16k_once','role':'judge','endpoint':endpoint_for_model(MODELS['judge']),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+16384,'validation':{'kind':'judge_selective_v2_row1200','row':1200,'packet_sha256':packet['packet_sha256']}}]
    else:raise SpendingBlocked('invalid mode')
    maxout=8192 if mode=='calibration' else 16384
    return {'schema':'industrial_judge_selective_v2_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'old_failed_response_sha256':hashlib.sha256(raw).hexdigest(),'old_reservation_id':row['reservation_id'],'prelaunch_inventory_sha256':hashlib.sha256((BASE/'prelaunch_inventory.json').read_bytes()).hexdigest(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(x['reservation_units'] for x in cases),'cash_reservation_upper_micro_cny':sum(x['input_reserved_bytes']*2+maxout*8 for x in cases),'max_output_tokens_each':maxout,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'three synthetic selective-v2 fixtures' if mode=='calibration' else 'one changed selective-v2 row1200 only; no dataset or training acceptance'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('tool calls forbidden')
    value=json.loads(message.get('content') or '');packet=codec.decode_packet(json.loads(case['body']['messages'][1]['content']));proto.validate_judgment(packet,value)
    if case['validation']['kind']=='judge_selective_v2_calibration':
        if value['verdict']!=case['validation']['expected_local_only'] or case['validation']['required_evidence_id'] not in value['evidence_refs'] or case['validation']['required_marker'] not in value['reason']:raise ValueError('selective semantic or reference mismatch')
    elif value['verdict']!='acceptable':raise SemanticSourceReviewRequired('non-acceptable result requires source adjudication')
    return value
