"""Exact offline review authorization; retained costs/halts never reset."""
import hashlib
import json
from pathlib import Path
import time

from .spending import SpendingBlocked

PURPOSE='source_bound_semantic_review_20261114'


def file_sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def value_sha(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def require_review(db,cfg,probe,model,maximum,input_bytes,purpose,request_scope,body):
    from .spending_reconciliation import require_financial_clearance
    require_financial_clearance(db,cfg)
    try:
        ref=probe['source_bound_judge_authorization'];auth_path=Path(ref['path'])
        if file_sha(auth_path)!=ref['sha256']:raise ValueError('authorization SHA changed')
        auth=json.loads(auth_path.read_text());plan_path=auth_path.parent/'plan.json'
        if file_sha(plan_path)!=auth['plan_file_sha256']:raise ValueError('plan SHA changed')
        plan=json.loads(plan_path.read_text());core_sha=value_sha(plan)
        if (auth.get('user_authorized') is not True or time.time()>=auth['expires_unix']
                or plan.get('schema')!='source_bound_semantic_review_v1'
                or cfg.get('paid_api_enabled') is not False or cfg.get('max_inflight')!=1
                or model!='deepseek-flash' or purpose!=PURPOSE or maximum!=8192
                or probe.get('plan_sha256')!=core_sha or probe.get('max_calls')!=len(plan['cases'])
                or probe.get('reservation_limit')!=plan['reservation_limit']
                or plan['original_control_sha256']!=file_sha('/opt/data/private/industrial-persistent/api_spending_control.json')
                or input_bytes>128000 or request_scope!=str((auth_path.parent/'review.api.jsonl').resolve())):
            raise ValueError('scope, output cap, expiry or project control mismatch')
        for name,h in plan['frozen_files'].items():
            if file_sha(name)!=h:raise ValueError('review source/data changed: '+name)
        cases=[case for case in plan['cases'] if case['case_id']==probe['case_id']]
        if len(cases)!=1:raise ValueError('case outside frozen review plan')
        case=cases[0]
        if value_sha(body)!=case['body_sha256'] or input_bytes!=case['input_bytes']:
            raise ValueError('exact review body or sizing changed')
        # Enforce the predeclared order at the reservation boundary, including
        # successful calibrations. A caller cannot jump past a failed review.
        for previous in plan['cases'][:plan['cases'].index(case)]:
            result_path=auth_path.parent/(previous['case_id']+'.json')
            result=json.loads(result_path.read_text())
            if (result.get('case_id')!=previous['case_id']
                    or result.get('rows')!=previous['rows']
                    or result.get('transport_and_format_passed') is not True
                    or result.get('calibration_passed') is not True):
                raise ValueError('previous review/calibration did not pass')
            prior=db.execute('SELECT r.status FROM contract_probe_attempts p JOIN reservations r ON r.id=p.reservation_id WHERE p.plan=? AND p.case_id=? AND r.id=?',
                (core_sha,previous['case_id'],result['reservation_id'])).fetchone()
            if prior!=('http_200',):raise ValueError('previous review has no settled successful reservation')
        allowance=cfg.get('cash_budget',{});halt=db.execute('select reason from cash_halts where allowance=?',(allowance.get('id'),)).fetchone()
        if halt not in (None,('IncompleteResponseError',)):raise ValueError('unexpected cash halt')
        unknown=db.execute('select count(*) from cash_reservations where allowance=? and usage_upper_micro is null',(allowance.get('id'),)).fetchone()[0]
        if unknown:raise ValueError('unknown cash usage')
    except (KeyError,ValueError,TypeError,OSError) as error:
        raise SpendingBlocked('source-bound offline review authorization invalid: '+str(error)) from error
    return {'plan_sha256':core_sha,'prior_halt_reason':'IncompleteResponseError','case_id':case['case_id']}
