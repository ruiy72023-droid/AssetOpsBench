import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
from industrial_agent import cash_budget as cash
from industrial_agent.spending import SpendingBlocked


def q(limit=50000):return {'id':'phase','limit_micro_cny':limit,'reserved_micro_cny':30000,'policy_sha256':'fixed'}


def test_concurrent_cash_reservations_cannot_overspend(tmp_path):
    path=tmp_path/'cash.sqlite'
    def attempt(i):
        try:
            with sqlite3.connect(path,timeout=30) as db:
                db.execute('BEGIN IMMEDIATE');cash.reserve(db,str(i),q())
            return True
        except SpendingBlocked:return False
    with ThreadPoolExecutor(max_workers=4) as pool:assert sum(pool.map(attempt,range(4)))==1


def test_actual_usage_unknown_failure_and_policy_changes_are_conservative(tmp_path):
    with sqlite3.connect(tmp_path/'cash.sqlite') as db:
        cash.reserve(db,'one',q());u=cash.settle(db,'one',q(),{'prompt_tokens':1000,'completion_tokens':100,'prompt_cache_hit_tokens':500,'prompt_cache_miss_tokens':500},None)
        assert u['usage_based_peak_upper_micro_cny']==1820
        cash.reserve(db,'two',q());u=cash.settle(db,'two',q(),None,'network_error')
        assert u['usage_based_peak_upper_micro_cny'] is None
        with pytest.raises(SpendingBlocked,match='halted'):cash.reserve(db,'three',q())
        with pytest.raises(SpendingBlocked,match='changed'):cash.reserve(db,'four',{**q(),'limit_micro_cny':100000})
        assert db.execute('SELECT reserved_micro FROM cash_reservations WHERE reservation_id="two"').fetchone()[0]==30000


def test_malformed_cache_usage_never_releases_reservation(tmp_path):
    with sqlite3.connect(tmp_path/'cash.sqlite') as db:
        cash.reserve(db,'one',q());u=cash.settle(db,'one',q(),{'prompt_tokens':1000,'completion_tokens':100,'prompt_cache_hit_tokens':100,'prompt_cache_miss_tokens':999},None)
        assert u['usage_based_peak_upper_micro_cny'] is None and u['halt_reason']


def test_spending_cash_and_token_settlement_share_durable_ledger(tmp_path,monkeypatch):
    from tests.industrial.test_spending import setup
    from industrial_agent import spending,account_quota
    import time,json
    monkeypatch.setattr(account_quota,'credential_binding',lambda *args:{'fixture':'cash_key'})
    cfg=setup(tmp_path,monkeypatch,cash_budget_required_models=['deepseek-flash'],cash_budget={
        'id':'one_phase','model':'deepseek-flash','binding':{'fixture':'cash_key'},'limit_micro_cny':50000,
        'expires_unix':int(time.time())+1000,'authorization_reference':'synthetic explicit finite grant',
        'peak_prices_cny_per_million':{'input_miss':2,'input_hit':0.04,'output':8}})
    r=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(r,{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},200)
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT usage_upper_micro FROM cash_reservations').fetchone()[0]==280
    receipt=json.loads((tmp_path/'receipts'/(r['id']+'_settled.json')).read_text())
    assert receipt['cash_usage']['usage_based_peak_upper_micro_cny']==280
    assert receipt['cash_usage']['platform_billed_cny_verified'] is False


def test_stale_local_ledger_cannot_reset_cash_when_nfs_receipts_survive(tmp_path):
    import json
    journal=tmp_path/'journal';journal.mkdir()
    prior=q();(journal/'old_reserved.json').write_text(json.dumps({'reservation_id':'old','cash_reservation':prior}))
    with sqlite3.connect(tmp_path/'stale.sqlite') as db:
        with pytest.raises(SpendingBlocked,match='stale restore'):
            cash.reserve(db,'new',{**prior,'receipt_directory':str(journal)})


def test_narrow_changed_input_diagnosis_preserves_halt_and_cannot_repeat(tmp_path):
    with sqlite3.connect(tmp_path/'cash.sqlite') as db:
        initial=q(100000);cash.reserve(db,'old',initial);cash.settle(db,'old',initial,{'prompt_tokens':1000,'completion_tokens':100},'IncompleteResponseError')
        revised={**initial,'resumption':{'failed_reservation':'old','grant_sha256':'reviewed_grant','prior_halt_reason':'IncompleteResponseError'}}
        cash.reserve(db,'diagnosis',revised);cash.settle(db,'diagnosis',revised,{'prompt_tokens':100,'completion_tokens':10},None)
        assert db.execute('SELECT reason FROM cash_halts').fetchone()[0]=='IncompleteResponseError'
        assert db.execute('SELECT COUNT(*) FROM cash_reservations').fetchone()[0]==2
        with pytest.raises(SpendingBlocked,match='already attempted'):cash.reserve(db,'repeat',revised)
        with pytest.raises(SpendingBlocked,match='halted'):cash.reserve(db,'ordinary',initial)


@pytest.mark.parametrize('tamper',[None,'new_body','used_amount','source_sha'])
def test_cash_resumption_requires_exact_revised_body_and_unchanged_history(tmp_path,tamper):
    import json,hashlib,time
    from industrial_agent.contract_probe import sha
    audit=tmp_path/'audit.json';audit.write_text(json.dumps({'all_original_visible_values_preserved':True,'workorder_result_hash_matches_public_pointer':True,'future_action_result_or_hidden_label_in_packet':False}))
    response=tmp_path/'old_response.json';response.write_text(json.dumps({'reservation_id':'old'}))
    body={'model':'deepseek-flash','max_tokens':8192,'messages':[{'role':'user','content':'new evidence protocol'}]}
    finding={'max_tokens':8192,'failed_body_sha256':'old_body_hash','response_path':str(response),'response_sha256':hashlib.sha256(response.read_bytes()).hexdigest()}
    grant={'allowance':'phase','prior_halt_reason':'IncompleteResponseError','prior_usage_upper_micro':280,
        'old_failed_body_sha256':'old_body_hash','new_body_sha256':sha(body),'source_audit_path':str(audit),
        'source_audit_sha256':hashlib.sha256(audit.read_bytes()).hexdigest(),'old_failed_reservation_id':'old'}
    if tamper=='new_body':grant['new_body_sha256']='different'
    if tamper=='used_amount':grant['prior_usage_upper_micro']=0
    if tamper=='source_sha':grant['source_audit_sha256']='different'
    a={'approved':True,'max_calls':1,'expires_unix':int(time.time())+1000,'plan_sha256':'fixed_plan','cash_resumption':grant}
    auth=tmp_path/'authorization.json';auth.write_text(json.dumps(a))
    probe={'plan_sha256':'fixed_plan','case_id':'judge_finish_v1','cash_resumption_authorization':{'path':str(auth),'sha256':hashlib.sha256(auth.read_bytes()).hexdigest()}}
    cfg={'generation_calibration_findings':{'judge':finding}}
    with sqlite3.connect(tmp_path/'cash.sqlite') as db:
        cash.reserve(db,'old',q());cash.settle(db,'old',q(),{'prompt_tokens':100,'completion_tokens':10},'IncompleteResponseError')
        if tamper:
            with pytest.raises(SpendingBlocked):cash.attach_reviewed_resumption(db,cfg,q(),probe,body)
        else:assert cash.attach_reviewed_resumption(db,cfg,q(),probe,body)['resumption']['failed_reservation']=='old'
