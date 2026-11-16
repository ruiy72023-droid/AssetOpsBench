import copy
import json
import sqlite3
import time

import pytest

from industrial_agent import account_quota as quota,spending
from tests.industrial.test_spending import setup


def configured(tmp_path,monkeypatch,limited=False,limit=1):
    binding={'fixture':'synthetic_no_key_read'}
    monkeypatch.setattr(quota,'credential_binding',lambda:binding)
    now=int(time.time())
    windows={name:{'mode':'unlimited','limit_points':None} for name in ('five_hour','weekly')}
    if limited:windows['five_hour']={'mode':'limited','limit_points':limit,'start_unix':now-1,'end_unix':now+300,'window_id':'synthetic_window','baseline_reference':'synthetic user allowance'}
    cfg=setup(tmp_path,monkeypatch,max_calls=20,account_quota_required=True,
        account_quota={'schema':'industrial_account_quota_v1','source':'user_confirmation','confirmation':'synthetic',
        'binding':binding,'windows':windows,'overage':{'enabled':True,'max_extra_cny':None},
        'point_coefficients_source':'synthetic test coefficients',
        'point_coefficients':{'deepseek-flash':{'input':1,'cached_input':0.5,'output':2}}})
    return cfg


def test_unlimited_windows_do_not_disable_finite_project_caps(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);cfg['max_calls']=1
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    r=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(r,{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},200)
    with pytest.raises(spending.SpendingBlocked,match='project batch'):spending.reserve('deepseek-flash',[],{'max_tokens':512})


def test_new_key_or_profile_cannot_inherit_old_unlimited_declaration(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch)
    monkeypatch.setattr(quota,'credential_binding',lambda:{'fixture':'different_key_or_profile'})
    with pytest.raises(spending.SpendingBlocked,match='stale'):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    assert not (tmp_path/'ledger.sqlite').exists()


def test_limited_points_reserve_settle_and_do_not_reset_on_config_reload(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch,limited=True,limit=.3)
    r=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(r,{'prompt_tokens':100,'completion_tokens':50,'total_tokens':150,
        'prompt_tokens_details':{'cached_tokens':20}},200)
    with sqlite3.connect(cfg['ledger_path']) as db:
        reserved,actual=db.execute('SELECT reserved_micro,actual_micro FROM account_point_reservations').fetchone()
    assert reserved>actual==19000
    second=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(second,{'prompt_tokens':1000,'completion_tokens':500,'total_tokens':1500},200)
    with pytest.raises(spending.SpendingBlocked,match='point allowance'):spending.reserve('deepseek-flash',[],{'max_tokens':512})


@pytest.mark.parametrize('change',['missing','expired','missing_rates','cash_cap','unknown_mode'])
def test_unusable_future_limited_configuration_blocks_before_network(tmp_path,monkeypatch,change):
    cfg=configured(tmp_path,monkeypatch,limited=True)
    if change=='missing':cfg.pop('account_quota')
    if change=='expired':cfg['account_quota']['windows']['five_hour']['end_unix']=int(time.time())-1
    if change=='missing_rates':cfg['account_quota']['point_coefficients']={}
    if change=='cash_cap':cfg['account_quota']['overage']['max_extra_cny']=10
    if change=='unknown_mode':cfg['account_quota']['windows']['weekly']['mode']='auto'
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    assert not (tmp_path/'ledger.sqlite').exists()


def test_standard_judge_does_not_inherit_coding_unlimited(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch)
    cfg['account_quota']['route_overrides']={'deepseek-flash':{'account_entitlement':'unknown'}}
    with pytest.raises(spending.SpendingBlocked,match='Coding unlimited'):
        quota.quote(cfg,'deepseek-flash',500,2048,purpose='judge')
    assert quota.quote(cfg,'deepseek-flash',500,2048,purpose='judge_stage_probe')==[]
    assert quota.quote(cfg,'deepseek-flash',500,8192,purpose='source_bound_semantic_review_20261114')==[]
    assert quota.quote(cfg,'glm-5.3',500,2048,purpose='coordinator')==[]


def test_future_deepseek_account_cannot_inherit_coding_windows(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch)
    cfg['account_quota']['route_overrides']={'deepseek-flash':{
        'quota_scope':'independent','account_entitlement':'confirmed_without_policy'}}
    with pytest.raises(spending.SpendingBlocked,match='own verified account policy'):
        quota.quote(cfg,'deepseek-flash',500,2048,purpose='judge')
