"""Bounded same-protocol sampling; reuse exact successful calibration bodies."""
import hashlib,json
from pathlib import Path
from .api_config import MODELS,API,PROFILE_SHA256,provenance,endpoint_for_model
from .config import load_budget
from .judge_stages import stage_proof,contract
from .spending import SpendingBlocked
from .api_sizing import input_bytes
ROOT=Path(__file__).resolve().parents[2]


def already_reviewed(cfg,sample_hash,body_sha):
    for p in Path(cfg['receipt_directory']).glob('*_judge_stage_passed.json'):
        try:
            d=json.loads(p.read_text())
            if (d.get('case_validation',{}).get('source',{}).get('sample_hash')==sample_hash
                    and d.get('request_body_sha256')==body_sha and stage_proof(cfg,d['stage'])):return d
        except (OSError,ValueError,KeyError,TypeError):continue
    return None


def build_plan(index):
    from .contract_probe import control_snapshot,sha
    cfg,control_sha=control_snapshot();budget,source=load_budget()
    if type(index) is not int or not 0<=index<27:raise SpendingBlocked('sample outside fixed27 manifest')
    if not stage_proof(cfg,'review_3'):raise SpendingBlocked('three representative reviews must pass first')
    jobs=ROOT/'artifacts/industrial/deepseek_calibration_20261108/sample_jobs.json';selected=json.loads(jobs.read_text())[index]
    if selected['status']!='eligible':raise SpendingBlocked('full sample context remains isolated; no truncation or cap increase')
    maximum=budget['generation']['judge_max_new_tokens']
    body={'model':MODELS['judge'],'stream':False,'max_tokens':maximum,**API['generation'],
        'messages':selected['messages'],'response_format':{'type':'json_object'}}
    finding=cfg.get('generation_calibration_findings',{}).get('judge',{})
    if (finding.get('model')==MODELS['judge'] and finding.get('failed_body_sha256')==sha(body)):
        raise SpendingBlocked('known incomplete exact Judge request; no paid replay')
    if already_reviewed(cfg,selected['sample_hash'],sha(body)):raise SpendingBlocked('reuse exact saved same-protocol judgment; do not repay')
    measured=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
    if measured>cfg['max_input_bytes'] or maximum>cfg['max_output_tokens']:raise SpendingBlocked('sample allowance mismatch')
    validation={'kind':'judge_stage','stage':'sample_'+str(index),'row':selected['row_0based'],
        'allowed_evidence_ids':selected['allowed_evidence_ids'],'source':{'path':str(jobs),'sha256':hashlib.sha256(jobs.read_bytes()).hexdigest(),'sample_hash':selected['sample_hash']}}
    case={'case_id':'judge_sample_'+str(index),'role':'judge','endpoint':endpoint_for_model(MODELS['judge']),
        'body':body,'body_sha256':sha(body),'input_reserved_bytes':measured,'reservation_units':measured+maximum,'validation':validation}
    return {'schema':'industrial_judge_sample_v1','sample_index':index,'api_profile_sha256':PROFILE_SHA256,
        'api':provenance(),'stage_contract':contract(),'budget_sha256':source['sha256'],'spending_control_sha256':control_sha,
        'endpoint':case['endpoint'],'cases':[case],'max_calls':1,'reservation_limit':case['reservation_units'],
        'max_output_tokens_each':maximum,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,
        'estimated_cny_if_contract_honored':None,'acceptance_scope':'sample observation only; candidate remains unaccepted until complete source review'}
