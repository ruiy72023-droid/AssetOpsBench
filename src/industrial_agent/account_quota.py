"""Account-window limits are independent of finite project API allowances.

Unlimited is explicit and bound to the configured provider/profile and key file
revision. Limited windows are conservative local allowances, never auto-reset.
No secret is read to inspect the binding; platform balances are not inferred.
"""
from decimal import Decimal,ROUND_CEILING
import hashlib
import json
import os
from pathlib import Path
import time

from .spending import SpendingBlocked


def credential_binding(model=None):
    from .api_config import API,PROFILE_SHA256,route_for_model
    route=route_for_model(model) if model is not None else API
    if os.getenv(route['key_env']):raise SpendingBlocked('account quota binding requires review for environment credential override')
    path=Path(route['key_file'])
    try:stat=path.stat()
    except FileNotFoundError:
        return {'api_profile_sha256':PROFILE_SHA256,'credential_source':'controlled_file','key_file':str(path),'present':False,'mtime_ns':None,'size':0}
    return {'api_profile_sha256':PROFILE_SHA256,'credential_source':'controlled_file',
            'key_file':str(path),'mtime_ns':stat.st_mtime_ns,'size':stat.st_size}


def validate(cfg,*,model=None):
    if not cfg.get('account_quota_required',False):return None  # synthetic fixtures
    q=cfg.get('account_quota')
    if not isinstance(q,dict) or q.get('schema')!='industrial_account_quota_v1':
        raise SpendingBlocked('missing account quota policy')
    if q.get('binding')!=(credential_binding(model) if model is not None else credential_binding()):
        raise SpendingBlocked('account quota declaration is stale after key/profile change; review limits before sending')
    if q.get('source')!='user_confirmation' or not q.get('confirmation'):
        raise SpendingBlocked('explicit account quota confirmation required')
    over=q.get('overage',{})
    if type(over.get('enabled')) is not bool:raise SpendingBlocked('explicit overage setting required')
    if over.get('max_extra_cny') is not None:
        raise SpendingBlocked('cash cap configured without verified cash pricing/usage contract; no RMB hard-cap claim')
    windows=q.get('windows',{})
    if set(windows)!={'five_hour','weekly'}:raise SpendingBlocked('both account quota window entries required')
    now=time.time()
    for name,w in windows.items():
        if w.get('mode')=='unlimited':
            if w.get('limit_points') is not None:raise SpendingBlocked('unlimited window must have explicit null limit')
        elif w.get('mode')=='limited':
            if (type(w.get('limit_points')) not in (int,float) or not Decimal(str(w['limit_points'])).is_finite() or w['limit_points']<=0
                    or type(w.get('start_unix')) is not int or type(w.get('end_unix')) is not int
                    or not w['start_unix']<=now<w['end_unix']
                    or w['end_unix']-w['start_unix']>(18000 if name=='five_hour' else 604800)
                    or not w.get('window_id') or not w.get('baseline_reference')):
                raise SpendingBlocked('limited quota window needs a current explicit allowance/baseline; no automatic refill')
        else:raise SpendingBlocked('quota window mode must be unlimited or limited')
    return q


def micro_points(input_tokens,output_tokens,rates,cached=0):
    value=((Decimal(input_tokens-cached)*Decimal(str(rates['input']))
            +Decimal(cached)*Decimal(str(rates['cached_input']))
            +Decimal(output_tokens)*Decimal(str(rates['output'])))/10000)*1000000
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def quote(cfg,model,input_bytes,maximum,*,purpose=None):
    q=validate(cfg)
    if q is None:return []
    route=q.get('route_overrides',{}).get(model)
    if route and route.get('account_entitlement')=='unknown':
        if purpose in {'judge_stage_probe','source_bound_semantic_review_20261114'}:
            return []  # Explicit finite lanes; shared authorization/cash/project caps still apply.
        raise SpendingBlocked('independent Judge route account limits unverified; Coding unlimited declaration does not apply')
    if route and route.get('quota_scope')=='independent':
        if not isinstance(route.get('account_policy'),dict):
            raise SpendingBlocked('independent provider requires its own verified account policy; no Coding quota inheritance')
        q=validate({'account_quota_required':True,'account_quota':route['account_policy']},model=model)
    limited=[(name,w) for name,w in q['windows'].items() if w['mode']=='limited']
    if not limited:return []
    if not q.get('point_coefficients_source'):
        raise SpendingBlocked('limited points require explicit coefficient provenance')
    rates=q.get('point_coefficients',{}).get(model)
    if (not isinstance(rates,dict) or set(rates)!={'input','cached_input','output'}
            or any(type(x) not in (int,float) or not Decimal(str(x)).is_finite() or x<0 for x in rates.values())):
        raise SpendingBlocked('limited points require verified per-model input/cache/output coefficients')
    rates=dict(rates)
    conservative={**rates,'input':max(rates['input'],rates['cached_input'])}
    amount=micro_points(input_bytes,maximum,conservative)
    result=[]
    for name,w in limited:
        key=hashlib.sha256(json.dumps([q['binding'],name,w['window_id']],sort_keys=True).encode()).hexdigest()
        result.append({'window_key':key,'name':name,'window_id':w['window_id'],
            'limit_micro':int((Decimal(str(w['limit_points']))*1000000).to_integral_value(rounding=ROUND_CEILING)),
            'reserved_micro':amount,'rates':rates})
    return result


def reserve(db,rid,quotes):
    if not quotes:return
    db.execute('CREATE TABLE IF NOT EXISTS account_point_reservations (reservation_id TEXT,window_key TEXT,reserved_micro INTEGER,actual_micro INTEGER,PRIMARY KEY(reservation_id,window_key))')
    for q in quotes:
        used=db.execute('SELECT COALESCE(SUM(COALESCE(actual_micro,reserved_micro)),0) FROM account_point_reservations WHERE window_key=?',(q['window_key'],)).fetchone()[0]
        if used+q['reserved_micro']>q['limit_micro']:
            raise SpendingBlocked('account '+q['name']+' point allowance exhausted; no request sent')
        db.execute('INSERT INTO account_point_reservations VALUES (?,?,?,NULL)',(rid,q['window_key'],q['reserved_micro']))


def settle(db,rid,quotes,usage):
    results=[]
    for q in quotes:
        actual=None
        if usage:
            prompt=usage.get('prompt_tokens');output=usage.get('completion_tokens')
            cached=(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0)
            if all(type(n) is int and n>=0 for n in (prompt,output,cached)) and cached<=prompt:
                actual=micro_points(prompt,output,q['rates'],cached)
        db.execute('UPDATE account_point_reservations SET actual_micro=? WHERE reservation_id=? AND window_key=?',(actual,rid,q['window_key']))
        results.append({'window':q['name'],'actual_micro':actual,'reserved_micro':q['reserved_micro']})
    return results
