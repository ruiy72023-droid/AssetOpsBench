"""Project-local CNY allowance, conservative peak pricing; not platform hard cap."""
from decimal import Decimal, ROUND_CEILING
import hashlib
import json
import time
from pathlib import Path
from .spending import SpendingBlocked


def quote(cfg,model,input_bytes,maximum):
    if model not in cfg.get('cash_budget_required_models',[]):return None
    from .account_quota import credential_binding
    p=cfg.get('cash_budget') or {}
    if (p.get('model')!=model or p.get('binding')!=credential_binding(model)
            or not p.get('id') or not p.get('authorization_reference')
            or type(p.get('expires_unix')) is not int or time.time()>=p['expires_unix']
            or type(p.get('limit_micro_cny')) is not int or p['limit_micro_cny']<=0
            or p.get('peak_prices_cny_per_million')!={'input_miss':2,'input_hit':0.04,'output':8}):
        raise SpendingBlocked('missing/stale independently authorized cash allowance')
    return {'id':p['id'],'limit_micro_cny':p['limit_micro_cny'],'receipt_directory':cfg['receipt_directory'],
        'reserved_micro_cny':input_bytes*2+maximum*8,
        'pricing':'peak_no_cache_reservation; usage settlement remains peak upper bound',
        'policy_sha256':hashlib.sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()}


def reserve(db,rid,q):
    if q is None:return
    db.execute('CREATE TABLE IF NOT EXISTS cash_allowances (id TEXT PRIMARY KEY,limit_micro INTEGER,policy_sha TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS cash_reservations (reservation_id TEXT PRIMARY KEY,allowance TEXT,reserved_micro INTEGER,usage_upper_micro INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS cash_halts (allowance TEXT PRIMARY KEY,reason TEXT)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cash_budget_migrations'").fetchone():
        migrations=db.execute('SELECT old_limit,new_limit,old_policy_sha,new_policy_sha,status,receipt_path,receipt_sha FROM cash_budget_migrations WHERE allowance=? ORDER BY rowid',(q['id'],)).fetchall()
        for i,(old_limit,new_limit,old_sha,new_sha,status,path,digest) in enumerate(migrations):
            if status!='active' or not path or not digest:raise SpendingBlocked('cash allowance migration incomplete; reconcile before requests')
            try:
                raw=Path(path).read_bytes();proof=json.loads(raw)
            except (OSError,ValueError,TypeError) as error:raise SpendingBlocked('cash allowance migration receipt missing or invalid') from error
            if (hashlib.sha256(raw).hexdigest()!=digest or proof.get('event')!='cash_allowance_increase_activated'
                or proof.get('allowance')!=q['id'] or proof.get('old_limit_micro')!=old_limit or proof.get('new_limit_micro')!=new_limit
                or proof.get('old_policy_sha256')!=old_sha or proof.get('new_policy_sha256')!=new_sha):raise SpendingBlocked('cash allowance migration receipt mismatch')
            if i and (migrations[i-1][1]!=old_limit or migrations[i-1][3]!=old_sha):raise SpendingBlocked('cash allowance migration chain broken')
        if migrations and (migrations[-1][1]!=q['limit_micro_cny'] or migrations[-1][3]!=q['policy_sha256']):raise SpendingBlocked('cash allowance migration policy mismatch')
    if q.get('receipt_directory'):
        for path in Path(q['receipt_directory']).glob('*_reserved.json'):
            saved=json.loads(path.read_text());prior=saved.get('cash_reservation') or {}
            if prior.get('id')!=q['id']:continue
            row=db.execute('SELECT reserved_micro,usage_upper_micro FROM cash_reservations WHERE reservation_id=?',(saved['reservation_id'],)).fetchone()
            if row is None or row[0]!=prior['reserved_micro_cny']:
                raise SpendingBlocked('cash ledger missing durable reservation; stale restore cannot reset spend')
            settled=path.with_name(saved['reservation_id']+'_settled.json')
            if settled.exists():
                usage=json.loads(settled.read_text()).get('cash_usage')
                if usage and row[1]!=usage.get('usage_based_peak_upper_micro_cny'):
                    raise SpendingBlocked('cash ledger differs from durable settlement; reconcile before resuming')
    old=db.execute('SELECT limit_micro,policy_sha FROM cash_allowances WHERE id=?',(q['id'],)).fetchone()
    if old and old!=(q['limit_micro_cny'],q['policy_sha256']):raise SpendingBlocked('cash policy changed; cannot refill/rebind old allowance')
    halt=db.execute('SELECT reason FROM cash_halts WHERE allowance=?',(q['id'],)).fetchone()
    if halt and q.get('bounded_protocol'):
        if halt[0]!=q['bounded_protocol'].get('prior_halt_reason'):raise SpendingBlocked('v2 campaign retained cash halt mismatch')
    elif halt:
        grant=q.get('resumption')
        if not grant or halt[0]!=grant.get('prior_halt_reason'):raise SpendingBlocked('cash allowance halted; no retry')
        db.execute('CREATE TABLE IF NOT EXISTS cash_resumption_attempts (allowance TEXT,failed_reservation TEXT,new_reservation TEXT,grant_sha TEXT,PRIMARY KEY(allowance,failed_reservation))')
        if db.execute('SELECT 1 FROM cash_resumption_attempts WHERE allowance=? AND failed_reservation=?',(q['id'],grant['failed_reservation'])).fetchone():raise SpendingBlocked('one-shot cash diagnosis already attempted')
        db.execute('INSERT INTO cash_resumption_attempts VALUES (?,?,?,?)',(q['id'],grant['failed_reservation'],rid,grant['grant_sha256']))
    used=db.execute('SELECT COALESCE(SUM(COALESCE(usage_upper_micro,reserved_micro)),0) FROM cash_reservations WHERE allowance=?',(q['id'],)).fetchone()[0]
    if used+q['reserved_micro_cny']>q['limit_micro_cny']:raise SpendingBlocked('remaining project CNY allowance insufficient; no request sent')
    db.execute('INSERT OR IGNORE INTO cash_allowances VALUES (?,?,?)',(q['id'],q['limit_micro_cny'],q['policy_sha256']))
    db.execute('INSERT INTO cash_reservations VALUES (?,?,?,NULL)',(rid,q['id'],q['reserved_micro_cny']))


def settle(db,rid,q,usage,failure):
    if q is None:return None
    upper=None
    if usage:
        prompt=usage.get('prompt_tokens');out=usage.get('completion_tokens')
        hit=usage.get('prompt_cache_hit_tokens',(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0))
        miss=usage.get('prompt_cache_miss_tokens')
        if (all(type(n) is int and n>=0 for n in (prompt,out,hit)) and hit<=prompt
                and (miss is None or type(miss) is int and miss>=0 and miss+hit==prompt)
                and ((usage.get('prompt_tokens_details') or {}).get('cached_tokens',hit)==hit)):
            upper=int((Decimal(prompt-hit)*2+Decimal(hit)*Decimal('0.04')+Decimal(out)*8).to_integral_value(rounding=ROUND_CEILING))
    db.execute('UPDATE cash_reservations SET usage_upper_micro=? WHERE reservation_id=?',(upper,rid))
    reason=failure or ('cash_usage_unverified' if upper is None else None)
    if upper is not None and upper>q['reserved_micro_cny']:reason='cash_usage_above_reserved_upper'
    if reason:db.execute('INSERT OR IGNORE INTO cash_halts VALUES (?,?)',(q['id'],reason))
    return {'allowance':q['id'],'reserved_micro_cny':q['reserved_micro_cny'],
        'usage_based_peak_upper_micro_cny':upper,'platform_billed_cny_verified':False,'halt_reason':reason}


def attach_reviewed_resumption(db,cfg,q,probe,body):
    """One changed-input diagnosis; old halt, charge and limit stay untouched."""
    if q is None or not probe or not probe.get('cash_resumption_authorization'):return q
    from .spending_reconciliation import verified_evidence
    from .contract_probe import sha
    proof=probe['cash_resumption_authorization'];a=verified_evidence(proof['path'],proof['sha256']);g=a.get('cash_resumption',{})
    finding=cfg.get('generation_calibration_findings',{}).get('judge',{})
    used=db.execute('SELECT COALESCE(SUM(COALESCE(usage_upper_micro,reserved_micro)),0) FROM cash_reservations WHERE allowance=?',(q['id'],)).fetchone()[0]
    unknown=db.execute('SELECT COUNT(*) FROM cash_reservations WHERE allowance=? AND usage_upper_micro IS NULL',(q['id'],)).fetchone()[0]
    source_path=Path(g.get('source_audit_path',''))
    if (a.get('approved') is not True or a.get('terminal_result') or a.get('max_calls')!=1
            or a.get('plan_sha256')!=probe.get('plan_sha256') or probe.get('case_id')!='judge_finish_v1'
            or not isinstance(a.get('expires_unix'),int) or time.time()>=a['expires_unix']
            or g.get('allowance')!=q['id'] or g.get('prior_halt_reason')!='IncompleteResponseError'
            or g.get('prior_usage_upper_micro')!=used or unknown
            or g.get('old_failed_body_sha256')!=finding.get('failed_body_sha256')
            or sha(body)==finding.get('failed_body_sha256') or g.get('new_body_sha256')!=sha(body)
            or body.get('max_tokens')!=8192 or finding.get('max_tokens')!=8192
            or not source_path.is_file() or hashlib.sha256(source_path.read_bytes()).hexdigest()!=g.get('source_audit_sha256')):
        raise SpendingBlocked('one-shot changed-input cash diagnosis evidence mismatch')
    audit=json.loads(source_path.read_text())
    if not audit.get('all_original_visible_values_preserved') or not audit.get('workorder_result_hash_matches_public_pointer') or audit.get('future_action_result_or_hidden_label_in_packet') is not False:
        raise SpendingBlocked('revised finish evidence not locally verified')
    response=Path(finding['response_path']);old=json.loads(response.read_text())
    if (hashlib.sha256(response.read_bytes()).hexdigest()!=finding['response_sha256']
            or old.get('reservation_id')!=g.get('old_failed_reservation_id')):raise SpendingBlocked('old failure evidence mismatch')
    return {**q,'resumption':{'grant_sha256':proof['sha256'],'failed_reservation':g['old_failed_reservation_id'],
        'prior_halt_reason':g['prior_halt_reason'],'source_audit_sha256':g['source_audit_sha256']}}
