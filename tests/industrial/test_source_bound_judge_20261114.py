import json
import sqlite3
import time
from pathlib import Path

import pytest
from industrial_agent import source_bound_judge_20261114 as gate
from industrial_agent import spending,account_quota
from tests.industrial.test_spending import setup


def authorized(tmp_path, monkeypatch):
    monkeypatch.setattr(account_quota,'credential_binding',lambda *args:{'fixture':'key'})
    cfg=setup(tmp_path,monkeypatch,paid_api_enabled=False,max_calls=40,batch_token_limit=1000000,max_inflight=1,
        cash_budget_required_models=['deepseek-flash'],cash_budget={'id':'phase','model':'deepseek-flash','binding':{'fixture':'key'},'limit_micro_cny':5000000,
        'expires_unix':int(time.time())+3600,'authorization_reference':'test bounded allowance',
        'peak_prices_cny_per_million':{'input_miss':2,'input_hit':0.04,'output':8}})
    old=spending._reserve_controlled(cfg,'deepseek-flash',1000,8192,[],{'max_tokens':8192},purpose='judge_stage_probe',request_scope='old')
    spending.settle(old,{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},200)
    with sqlite3.connect(cfg['ledger_path']) as db:
        db.execute('INSERT INTO cash_halts VALUES (?,?)',('phase','IncompleteResponseError'))
    out=tmp_path/'review';out.mkdir()
    body={'model':'deepseek-flash','messages':[],'max_tokens':8192}
    source=out/'source';source.write_text('retained source')
    scope=str((out/'review.api.jsonl').resolve())
    plan={'schema':'source_bound_semantic_review_v1','original_control_sha256':'control',
          'cases':[{'case_id':'first','body_sha256':gate.value_sha(body),'input_bytes':1000,'rows':[-1]},
                   {'case_id':'second','body_sha256':gate.value_sha({**body,'messages':[{'role':'user','content':'second'}]}),'input_bytes':1000,'rows':[0]}],
          'reservation_limit':20000,'frozen_files':{str(source):gate.file_sha(source)}}
    p=out/'plan.json';p.write_text(json.dumps(plan))
    auth=out/'authorization.json';auth.write_text(json.dumps({'user_authorized':True,'expires_unix':int(time.time())+3600,'plan_file_sha256':gate.file_sha(p)}))
    real_sha=gate.file_sha
    monkeypatch.setattr(gate,'file_sha',lambda path:'control' if str(path)=='/opt/data/private/industrial-persistent/api_spending_control.json' else real_sha(path))
    probe={'source_bound_judge_authorization':{'path':str(auth),'sha256':real_sha(auth)},
           'plan_sha256':gate.value_sha(plan),'case_id':'first','max_calls':2,'reservation_limit':20000}
    return cfg,out,body,probe,scope


def reserve(cfg,body,probe,scope):
    return spending._reserve_controlled(cfg,'deepseek-flash',1000,8192,body['messages'],body,purpose=gate.PURPOSE,request_scope=scope,probe=probe)


def test_serial_scope_preserves_old_halt_and_charges(tmp_path,monkeypatch):
    cfg,out,body,probe,scope=authorized(tmp_path,monkeypatch)
    before={p.name:gate.file_sha(p) for p in Path(cfg['receipt_directory']).glob('*.json')}
    with pytest.raises(spending.SpendingBlocked):reserve(cfg,body,{**probe,'case_id':'second'},scope)
    first=reserve(cfg,body,probe,scope)
    spending.settle(first,{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},200)
    (out/'first.json').write_text(json.dumps({'case_id':'first','rows':[-1],'transport_and_format_passed':True,'calibration_passed':True,'reservation_id':first['id']}))
    second=reserve(cfg,{**body,'messages':[{'role':'user','content':'second'}]},{**probe,'case_id':'second'},scope)
    spending.settle(second,{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},200)
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('select count(*) from reservations').fetchone()[0]==3
        assert db.execute('select reason from cash_halts').fetchone()[0]=='IncompleteResponseError'
        assert db.execute('select sum(usage_upper_micro) from cash_reservations').fetchone()[0]==3*280
    assert all(gate.file_sha(Path(cfg['receipt_directory'])/name)==h for name,h in before.items())
    with pytest.raises(spending.SpendingBlocked):reserve(cfg,body,probe,scope)


@pytest.mark.parametrize('change',['body','scope','plan','source','expired','unexpected_halt','unknown_usage'])
def test_tampering_or_unknown_finances_cannot_reserve(tmp_path,monkeypatch,change):
    cfg,out,body,probe,scope=authorized(tmp_path,monkeypatch)
    if change=='body':body={**body,'max_tokens':16384}
    if change=='scope':scope+='-different'
    if change=='plan':(out/'plan.json').write_text('{}')
    if change=='source':(out/'source').write_text('changed')
    if change=='expired':
        auth=out/'authorization.json';a=json.loads(auth.read_text());a['expires_unix']=0;auth.write_text(json.dumps(a));probe['source_bound_judge_authorization']['sha256']=gate.file_sha(auth)
    if change in {'unexpected_halt','unknown_usage'}:
        with sqlite3.connect(cfg['ledger_path']) as db:
            if change=='unexpected_halt':db.execute("update cash_halts set reason='HTTP429'")
            else:db.execute('update cash_reservations set usage_upper_micro=null')
    with pytest.raises(spending.SpendingBlocked):reserve(cfg,body,probe,scope)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
