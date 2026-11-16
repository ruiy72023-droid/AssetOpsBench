import hashlib,json,sqlite3
import pytest
from industrial_agent.batch_budget_extension import increase
from industrial_agent.spending import SpendingBlocked


def setup(tmp_path):
    db=tmp_path/'ledger.sqlite';journal=tmp_path/'receipts';path=tmp_path/'control.json'
    with sqlite3.connect(db) as con:
        con.execute('create table reservations (id text primary key,batch text,reserved integer,actual integer,status text)')
        con.execute("insert into reservations values ('old','batch',200,100,'http_200')")
    data={'paid_api_enabled':False,'batch_id':'batch','max_calls':40,'batch_token_limit':1000000,'ledger_path':str(db),'receipt_directory':str(journal),'cash_budget':{'limit_micro_cny':5000000},'total_output_limit_validated_models':[]}
    path.write_text(json.dumps(data));return path,db,data


def run(path):return increase(path,new_max_calls=1800,new_token_limit=8000000,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),authorization_reference='explicit synthetic budget instruction')


def test_increase_preserves_old_ledger_and_every_other_setting(tmp_path):
    path,db,old=setup(tmp_path);r=run(path);new=json.loads(path.read_text())
    assert new=={**old,'max_calls':1800,'batch_token_limit':8000000} and r['retained_request_count']==1 and r['retained_accounted_units']==100
    with sqlite3.connect(db) as con:assert con.execute('select * from reservations').fetchall()==[('old','batch',200,100,'http_200')]
    assert len(list((tmp_path/'receipts').glob('*.json')))==2


def test_inflight_blocks_before_control_change(tmp_path):
    path,db,old=setup(tmp_path)
    with sqlite3.connect(db) as con:con.execute("insert into reservations values ('busy','batch',200,NULL,'reserved')")
    with pytest.raises(SpendingBlocked):run(path)
    assert json.loads(path.read_text())==old


def test_no_decrease_stale_hash_or_unpaused_call(tmp_path):
    path,db,old=setup(tmp_path);sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(SpendingBlocked):increase(path,new_max_calls=39,new_token_limit=8000000,expected_sha256=sha,authorization_reference='test')
    with pytest.raises(SpendingBlocked):increase(path,new_max_calls=1800,new_token_limit=8000000,expected_sha256='wrong',authorization_reference='test')
    old['paid_api_enabled']=True;path.write_text(json.dumps(old))
    with pytest.raises(SpendingBlocked):run(path)
