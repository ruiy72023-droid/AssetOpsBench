import hashlib,json,sqlite3,time
import pytest
from industrial_agent import cash_budget,cash_allowance_extension as ext
from industrial_agent.spending import SpendingBlocked,persist


def setup(tmp_path):
    db=tmp_path/'ledger.sqlite';journal=tmp_path/'receipts';path=tmp_path/'control.json'
    policy={'id':'phase','model':'deepseek-flash','limit_micro_cny':5000000,'binding':{'fixture':'same-key'},'authorization_reference':'original controlled budget','expires_unix':int(time.time())+3600,'peak_prices_cny_per_million':{'input_miss':2,'input_hit':0.04,'output':8}}
    cfg={'paid_api_enabled':False,'batch_id':'batch','ledger_path':str(db),'receipt_directory':str(journal),'cash_budget':policy,'total_output_limit_validated_models':[]}
    path.write_text(json.dumps(cfg));q={'id':'phase','limit_micro_cny':5000000,'reserved_micro_cny':30000,'policy_sha256':ext.policy_sha(policy),'receipt_directory':str(journal)}
    with sqlite3.connect(db) as con:
        con.execute('create table reservations (id text primary key,batch text,reserved integer,actual integer,status text)')
        con.execute("insert into reservations values ('old','batch',1100,110,'http_200')")
        cash_budget.reserve(con,'old',q);result=cash_budget.settle(con,'old',q,{'prompt_tokens':100,'completion_tokens':10},'IncompleteResponseError')
    persist(journal,{'reservation_id':'old','event':'reserved','cash_reservation':q})
    persist(journal,{'reservation_id':'old','event':'settled','cash_usage':result})
    return path,db,journal,cfg,q


def run(path):return ext.increase(path,new_limit_micro=10000000,expected_control_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),authorization_reference='explicit synthetic approval to increase to ten')


def newquote(path,q):
    cfg=json.loads(path.read_text());return {**q,'limit_micro_cny':cfg['cash_budget']['limit_micro_cny'],'policy_sha256':ext.policy_sha(cfg['cash_budget'])}


def test_authorized_increase_preserves_usage_halt_and_ledger(tmp_path):
    path,db,journal,old,q=setup(tmp_path);original=path.read_bytes();r=run(path);new=json.loads(path.read_text())
    assert new=={**old,'cash_budget':{**old['cash_budget'],'limit_micro_cny':10000000}}
    assert r['retained_usage_upper_micro']==280 and r['remaining_after_retained_usage_micro']==9999720 and not r['cash_halt_cleared']
    with sqlite3.connect(db) as con:
        assert con.execute('select * from reservations').fetchall()==[('old','batch',1100,110,'http_200')]
        assert con.execute('select reason from cash_halts').fetchone()==('IncompleteResponseError',)
        assert con.execute('select status from cash_budget_migrations').fetchone()==('active',)
        with pytest.raises(SpendingBlocked,match='halted'):cash_budget.reserve(con,'ordinary',newquote(path,q))
        approved={**newquote(path,q),'bounded_protocol':{'prior_halt_reason':'IncompleteResponseError'}};cash_budget.reserve(con,'bounded',approved)
    path.write_bytes(original)
    with sqlite3.connect(db) as con:
        with pytest.raises(SpendingBlocked):cash_budget.reserve(con,'stale_restore',q)


def test_tampered_receipt_rejects_before_change(tmp_path):
    path,db,journal,old,q=setup(tmp_path);(journal/'old_settled.json').write_text('{}')
    with pytest.raises(SpendingBlocked,match='receipt'):run(path)
    assert json.loads(path.read_text())==old


@pytest.mark.parametrize('blocker',['inflight','unknown','stale','unpaused'])
def test_increase_fails_closed_on_unresolved_state(tmp_path,blocker):
    path,db,journal,old,q=setup(tmp_path);sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with sqlite3.connect(db) as con:
        if blocker=='inflight':con.execute("insert into reservations values ('busy','batch',20,NULL,'reserved')")
        if blocker=='unknown':con.execute("update cash_reservations set usage_upper_micro=NULL where reservation_id='old'")
    if blocker=='stale':sha='wrong'
    if blocker=='unpaused':old['paid_api_enabled']=True;path.write_text(json.dumps(old));sha=hashlib.sha256(path.read_bytes()).hexdigest()
    before=path.read_bytes()
    with pytest.raises(SpendingBlocked):ext.increase(path,new_limit_micro=10000000,expected_control_sha256=sha,authorization_reference='test')
    assert path.read_bytes()==before


def test_crash_before_activation_blocks_even_bounded_requests(tmp_path,monkeypatch):
    path,db,journal,old,q=setup(tmp_path);real=ext.persist
    def flaky(directory,record):
        if record['event']=='cash_allowance_increase_activated':raise OSError('simulated durable write failure')
        return real(directory,record)
    monkeypatch.setattr(ext,'persist',flaky)
    with pytest.raises(OSError):run(path)
    with sqlite3.connect(db) as con:
        assert con.execute('select status from cash_budget_migrations').fetchone()==('preparing',)
        with pytest.raises(SpendingBlocked,match='migration incomplete'):
            cash_budget.reserve(con,'bounded',{**newquote(path,q),'bounded_protocol':{'prior_halt_reason':'IncompleteResponseError'}})


def test_missing_or_modified_activation_receipt_blocks_future_requests(tmp_path):
    path,db,journal,old,q=setup(tmp_path);r=run(path);open(r['activation_receipt'],'w').write('{}')
    with sqlite3.connect(db) as con:
        with pytest.raises(SpendingBlocked,match='migration receipt'):
            cash_budget.reserve(con,'bounded',{**newquote(path,q),'bounded_protocol':{'prior_halt_reason':'IncompleteResponseError'}})


def test_stale_ledger_with_durable_orphan_receipt_cannot_increase(tmp_path):
    path,db,journal,old,q=setup(tmp_path)
    persist(journal,{'reservation_id':'lost','event':'reserved','cash_reservation':q})
    with pytest.raises(SpendingBlocked,match='stale restore'):run(path)
    assert json.loads(path.read_text())==old


def test_explicit_budget_and_expiration_renewal_preserves_prior_spend(tmp_path):
    path,db,journal,old,q=setup(tmp_path)
    expires=int(time.time())+30*86400
    reference='user authorizes needed DeepSeek reviews with phase-sized budgets'
    result=ext.increase(path,new_limit_micro=50000000,
        expected_control_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        authorization_reference=reference,new_expires_unix=expires)
    new=json.loads(path.read_text())
    assert new=={**old,'cash_budget':{**old['cash_budget'],'limit_micro_cny':50000000,
        'expires_unix':expires,'authorization_reference':reference}}
    assert result['retained_usage_upper_micro']==280
    assert result['old_expires_unix']==old['cash_budget']['expires_unix'] and result['new_expires_unix']==expires
    with sqlite3.connect(db) as con:
        assert con.execute('select * from reservations').fetchall()==[('old','batch',1100,110,'http_200')]
        assert con.execute('select reason from cash_halts').fetchone()==('IncompleteResponseError',)
        with pytest.raises(SpendingBlocked,match='halted'):cash_budget.reserve(con,'ordinary',newquote(path,q))
        cash_budget.reserve(con,'bounded',{**newquote(path,q),'bounded_protocol':{'prior_halt_reason':'IncompleteResponseError'}})


@pytest.mark.parametrize('expires',[0,True,'future',None])
def test_invalid_or_shorter_expiration_rejected_before_mutation(tmp_path,expires):
    path,db,journal,old,q=setup(tmp_path);before=path.read_bytes()
    # A valid integer that is later than now but earlier than the old window.
    if expires is None:expires=int(time.time())+60
    with pytest.raises(SpendingBlocked,match='expiration'):
        ext.increase(path,new_limit_micro=50000000,
            expected_control_sha256=hashlib.sha256(before).hexdigest(),
            authorization_reference='explicit renewal',new_expires_unix=expires)
    assert path.read_bytes()==before
