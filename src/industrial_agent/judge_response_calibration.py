"""Three exact v3 requests: real row66, explicit negative, missing evidence."""
import hashlib,json
from pathlib import Path
from . import judge_review_response_contract as response_contract
from .spending import SpendingBlocked
ROOT=Path(__file__).resolve().parents[2]
PREPARED=ROOT/'artifacts/industrial/judge_protocol_live_20261109/proposed_response_contract_v3'


def build_plan():
    from .contract_probe import control_snapshot,sha
    from .api_config import provenance,PROFILE_SHA256,MODELS,endpoint_for_model
    from .judge_stages import contract
    from .config import load_budget
    cfg,control_sha=control_snapshot()
    inventory=json.loads((PREPARED.parent/'final_inventory.json').read_text())
    for path in (PREPARED/'requests.jsonl',PREPARED/'local_expected_not_sent.json'):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=inventory.get(str(path.relative_to(ROOT))):
            raise SpendingBlocked('frozen v3 calibration inputs changed')
    jobs=[json.loads(x) for x in (PREPARED/'requests.jsonl').read_text().splitlines()]
    gold=json.loads((PREPARED/'local_expected_not_sent.json').read_text());cases=[]
    if len(jobs)!=3 or [g['expected_calibration_verdict'] for g in gold]!=['acceptable','error','uncertain']:
        raise SpendingBlocked('fixed three-way calibration manifest mismatch')
    if MODELS['judge']!='deepseek-flash' or endpoint_for_model(MODELS['judge'])!='https://api.deepseek.com/chat/completions':
        raise SpendingBlocked('exact selected Judge route required')
    for i,(job,expected) in enumerate(zip(jobs,gold)):
        request=response_contract.render_request(job['packet'])
        if job['case_id']!=i or expected['case_id']!=i or request!=job['request']:
            raise SpendingBlocked('v3 input/source contract changed')
        body=request['body'];measured=request['input_reserved_bytes']
        if (request['status']!='prepared_offline' or measured>cfg['max_input_bytes'] or body['max_tokens']!=8192
            or body['thinking']!={'type':'enabled'} or body['reasoning_effort']!='max' or 8192>cfg['max_output_tokens']):
            raise SpendingBlocked('unchanged v3 input/output/reasoning allowance required')
        cases.append({'case_id':'response_v3_'+str(i),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),
            'body':body,'body_sha256':sha(body),'input_reserved_bytes':measured,'reservation_units':measured+8192,
            'validation':{'kind':'judge_response_contract_v3','name':expected['name'],'scope':'representative_three_way_calibration',
                'expected_calibration_verdict':expected['expected_calibration_verdict'],'response_contract':response_contract.descriptor()}})
    return {'schema':'industrial_judge_response_calibration_v3','api_profile_sha256':PROFILE_SHA256,'api':provenance(),
        'stage_contract':contract(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,
        'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':3,'reservation_limit':sum(c['reservation_units'] for c in cases),
        'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),
        'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'only three representative v3 cases; no16K, candidate acceptance or training'}


def validate_response(case,message):
    if message.get('tool_calls'):raise ValueError('review must not call tools')
    packet=json.loads(case['body']['messages'][1]['content'])
    value=response_contract.validate_judgment(packet,json.loads(message.get('content') or ''))
    if value['verdict']!=case['validation']['expected_calibration_verdict']:
        raise ValueError('v3 calibration verdict mismatch')
    return value
