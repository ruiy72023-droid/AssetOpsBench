"""Read-only, evidence-bound row50 usage audit; does not resolve a halt."""
import base64,hashlib,json,sqlite3
from decimal import Decimal,ROUND_CEILING
from pathlib import Path
from .provider import read_usage
from .spending import SpendingBlocked
from . import judge_reason_policy_v4 as policy
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/finish_samples_20261109'
RID='ebb0277dc53b4ec693df0d815cc86c20'


def _hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def arithmetic(usage):
    prompt=usage['prompt_tokens'];output=usage['completion_tokens'];total=usage['total_tokens'];hit=usage.get('prompt_cache_hit_tokens',0);miss=usage.get('prompt_cache_miss_tokens',prompt-hit)
    if any(type(v) is not int or v<0 for v in (prompt,output,total,hit,miss)) or hit+miss!=prompt or total!=prompt+output:raise SpendingBlocked('inconsistent provider usage')
    if (usage.get('prompt_tokens_details') or {}).get('cached_tokens',hit)!=hit:raise SpendingBlocked('conflicting cache usage')
    return int((Decimal(miss)*2+Decimal(hit)*Decimal('0.04')+Decimal(output)*8).to_integral_value(rounding=ROUND_CEILING))


def inspect():
    from .contract_probe import sha
    from .spending_reconciliation import calibration_history_snapshot
    from .judge_finish_sampling import verify_calibration
    verify_calibration()
    inventory=json.loads((BASE/'final_inventory.json').read_text());paths=[BASE/'campaign/plan.json',BASE/'receipt_verified_summary.json',BASE/'campaign'/f'{RID}_response.json']
    for path in paths:
        if _hash(path)!=inventory.get(str(path.relative_to(ROOT))):raise SpendingBlocked('frozen row50 evidence mismatch')
    plan=json.loads(paths[0].read_text());summary=json.loads(paths[1].read_text());saved=json.loads(paths[2].read_text());case=plan['cases'][0]
    if case['validation']['row']!=50 or summary['rows'][0]['reservation_id']!=RID or saved['reservation_id']!=RID or saved['wire_body_sha256']!=case['body_sha256'] or sha(case['body'])!=case['body_sha256'] or saved['actual_request_url']!=case['endpoint']:
        raise SpendingBlocked('row50 provenance mismatch')
    raw=base64.b64decode(saved['original_response_body_b64'],validate=True)
    if hashlib.sha256(raw).hexdigest()!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data']:raise SpendingBlocked('response bytes mismatch')
    data=saved['data'];usage=read_usage(data)
    if data.get('model')!='deepseek-flash' or data['choices'][0]['finish_reason']!='stop' or usage is None:raise SpendingBlocked('row50 response incomplete')
    original=json.loads(data['choices'][0]['message']['content']);packet=json.loads(case['body']['messages'][1]['content']);policy.validate_historical(packet,original)
    if len(original['reason'])!=414 or original['verdict']!='acceptable':raise SpendingBlocked('row50 historical decision changed')
    cfg=json.loads(Path('/opt/data/private/industrial-persistent/api_spending_control.json').read_text());journal=Path(cfg['receipt_directory']);reserved_path=journal/(RID+'_reserved.json');settled_path=journal/(RID+'_settled.json');reserved=json.loads(reserved_path.read_text());settled=json.loads(settled_path.read_text());cash=settled['cash_usage'];computed=arithmetic(usage)
    if (reserved['reservation_id']!=RID or settled['reservation_id']!=RID or settled['http_status']!=200
        or settled['reported_tokens']!=usage['total_tokens'] or settled['halt_reason']!='ValidationError'
        or cash['halt_reason']!='ValidationError' or cash['usage_based_peak_upper_micro_cny']!=computed
        or cash['reserved_micro_cny']!=reserved['cash_reservation']['reserved_micro_cny']
        or cash['reserved_micro_cny']!=case['input_reserved_bytes']*2+8192*8 or computed>cash['reserved_micro_cny']):
        raise SpendingBlocked('row50 settlement, reservation or arithmetic mismatch')
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        db.execute('BEGIN');row=db.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?',(RID,)).fetchone()
        cash_row=db.execute('SELECT allowance,reserved_micro,usage_upper_micro FROM cash_reservations WHERE reservation_id=?',(RID,)).fetchone()
        if row!=(cfg['batch_id'],case['reservation_units'],usage['total_tokens'],'http_200') or cash_row!=(cash['allowance'],cash['reserved_micro_cny'],computed):raise SpendingBlocked('row50 ledger mismatch')
        count=db.execute('SELECT count(*) FROM reservations').fetchone()[0];inflight=db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0];halts=db.execute('SELECT allowance,reason FROM cash_halts').fetchall()
        history=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True)
    return {'row':50,'request_id':data.get('id'),'reservation_id':RID,'usage':usage,'peak_usage_upper_micro_cny':computed,
        'project_ledger_matches_provider_usage':True,'prior_failure_classification':'original response-schema ValidationError; settled usage known',
        'original_v3_strict_valid':False,'historical_v4_field_checks_valid':True,'old_settlement_halt_reason':settled['halt_reason'],
        'original_failure_rewritten':False,'financial_settlement_clean':False,'formal_sample_accepted':False,'candidate_accepted':False,
        'platform_actual_billing_independently_verified':False,'reservation_count':count,'inflight':inflight,'cash_halts':[list(x) for x in halts],
        'historical_receipts_sha256':history['receipt_sha256'],'raw_response_sha256':saved['raw_response_sha256'],
        'reserved_receipt_sha256':_hash(reserved_path),'settled_receipt_sha256':_hash(settled_path),'paid_calls':0}
