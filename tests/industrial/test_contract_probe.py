"""Fixed bootstrap lane tests use only synthetic keys and MockTransport."""
import copy
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from industrial_agent import contract_probe as probe,spending
from industrial_agent.api_config import MODELS
from tests.industrial.test_spending import setup


def prepared(tmp_path,monkeypatch,approved=True,**authorization):
    cfg=setup(tmp_path,monkeypatch,paid_api_enabled=False,max_calls=20,batch_token_limit=500000,
        max_inflight=1,complete_task_envelope_required=True,allowed_models=list(MODELS.values()),
        total_output_limit_validated_models=[],generation_calibration_required=True,generation_calibrations={})
    directory=tmp_path/'probe';probe.prepare(directory)
    auth=json.loads((directory/'authorization.json').read_text())
    auth.update(approved=approved,approval_reference='synthetic approval only',**authorization)
    (directory/'authorization.json').write_text(json.dumps(auth))
    return cfg,directory


def test_key_alone_does_not_authorize_fixed_probe_or_ordinary_api(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch,approved=False)
    def forbidden(*args):raise AssertionError('must not read a key without approval')
    monkeypatch.setattr(probe,'credential',forbidden)
    with pytest.raises(spending.SpendingBlocked,match='approval'):probe.run(d)
    with pytest.raises(spending.SpendingBlocked,match='paused'):spending.control()
    assert not (tmp_path/'ledger.sqlite').exists()


def test_enterprise_probe_does_not_misrepresent_subscription_points_as_standard_api_yuan(tmp_path,monkeypatch):
    _,d=prepared(tmp_path,monkeypatch,approved=False)
    plan=json.loads((d/'plan.json').read_text())
    assert plan['endpoint']=='https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'
    assert plan['billing_mode']=='enterprise_subscription_points_with_account_configured_overage'
    assert plan['estimated_cny_if_contract_honored'] is None
    assert plan['estimated_subscription_points'] is None
    assert all(c['body']['model'] in MODELS.values() and c['body']['max_tokens']==2048 for c in plan['cases'])


@pytest.mark.parametrize('change',['payload','source','expired','expanded','no_reference'])
def test_changed_or_unapproved_plan_stops_before_reservation(tmp_path,monkeypatch,change):
    _,d=prepared(tmp_path,monkeypatch)
    auth=json.loads((d/'authorization.json').read_text())
    if change=='payload':
        p=json.loads((d/'plan.json').read_text());p['cases'][0]['body']['max_tokens']=32768
        (d/'plan.json').write_text(json.dumps(p))
    if change=='source':monkeypatch.setattr(probe,'prompt_contract_sha256',lambda:'changed')
    if change=='expired':auth['expires_unix']=int(time.time())-1
    if change=='expanded':auth['max_calls']=4
    if change=='no_reference':auth['approval_reference']=''
    (d/'authorization.json').write_text(json.dumps(auth))
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_experts')
    assert not (tmp_path/'ledger.sqlite').exists()


def test_one_approval_cannot_be_replayed_or_expand_to_other_cases(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch,max_calls=1)
    case,r=probe.authorize_request(d,'native_echo_experts')
    spending.settle(r,{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20},200)
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_experts')
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_teacher')
    assert json.loads((tmp_path/'control.json').read_text())==cfg


def test_probe_uses_shared_serial_reservation_with_other_process_equivalents(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch)
    def attempt(case):
        try:return probe.authorize_request(d,case)[1]
        except spending.SpendingBlocked:return None
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(attempt,['native_echo_experts','native_echo_teacher']))
    assert sum(r is not None for r in results)==1
    r=next(r for r in results if r)
    spending.settle(r,None,None)
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_judge')


def transport(monkeypatch,kind='ok'):
    requests=[];secret='synthetic-secret-not-real'
    def handle(request):
        requests.append(request);body=json.loads(request.content)
        if kind=='403':return httpx.Response(403,json={'error':{'message':secret}},request=request)
        usage={'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}
        data={'model':body['model'],'usage':usage,'choices':[{'finish_reason':'tool_calls','message':{
            'role':'assistant','content':None,'reasoning_content':'synthetic thinking',
            'tool_calls':[{'id':'native_id','type':'function','function':{'name':'synthetic_echo','arguments':'{"value":7}'}}]}}]}
        if kind=='over':data['usage']={'prompt_tokens':10,'completion_tokens':3000,'total_tokens':3010}
        if kind=='length':data['choices'][0]['finish_reason']='length'
        if kind=='missing_usage':data.pop('usage')
        if kind=='wrong_model':data['model']='other'
        if kind=='bad_tool':data['choices'][0]['message']['tool_calls'][0]['function']['arguments']='{"value":8}'
        if kind=='key_echo':
            data['choices'][0]['message']['reasoning_content']=secret
            data['usage']['accidental_echo']=secret
        return httpx.Response(200,json=data,request=request)
    real=httpx.Client
    monkeypatch.setattr(probe,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(probe,'credential',lambda *args:secret)
    return requests,secret


def test_three_fixed_smoke_observations_do_not_open_any_business_gate(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch);requests,_=transport(monkeypatch)
    result=probe.run(d)
    assert len(requests)==3 and result['paid_attempts']==3 and not result['stopped_on_error']
    assert all(row['status']=='observed_smoke_pass' for row in result['rows'])
    assert not result['purpose_acceptance_created'] and not result['total_output_acceptance_created']
    assert json.loads((tmp_path/'control.json').read_text())==cfg
    with pytest.raises(spending.SpendingBlocked,match='paused'):spending.control()
    with pytest.raises(spending.SpendingBlocked):probe.run(d)
    assert len(requests)==3
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT SUM(actual) FROM reservations').fetchone()[0]==90


@pytest.mark.parametrize('kind',['403','over','length','missing_usage','wrong_model','bad_tool'])
def test_first_error_stops_rest_and_halts_shared_batch_without_retry(tmp_path,monkeypatch,kind):
    cfg,d=prepared(tmp_path,monkeypatch);requests,secret=transport(monkeypatch,kind)
    result=probe.run(d)
    assert result['stopped_on_error'] and len(requests)==1 and result['paid_attempts']==1
    assert all(secret not in p.read_text() for p in d.glob('*.json'))
    with pytest.raises(spending.SpendingBlocked):probe.run(d)
    assert len(requests)==1
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT COUNT(*) FROM halted_batches').fetchone()[0]==1


def test_accidental_key_echo_is_redacted_from_persistent_response(tmp_path,monkeypatch):
    _,d=prepared(tmp_path,monkeypatch,max_calls=1);requests,secret=transport(monkeypatch,'key_echo')
    assert probe.run(d)['paid_attempts']==1
    assert all(secret not in p.read_text() for p in d.glob('*.json'))
    assert len(requests)==1


def test_fixed_probe_does_not_claim_or_steal_existing_business_envelope(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch)
    with sqlite3.connect(cfg['ledger_path']) as db:
        db.execute('CREATE TABLE task_envelopes (batch TEXT PRIMARY KEY,scope TEXT,status TEXT)')
        db.execute('INSERT INTO task_envelopes VALUES (?,?,?)',(cfg['batch_id'],'business_task','active'))
    with pytest.raises(spending.SpendingBlocked,match='another task'):probe.authorize_request(d,'native_echo_experts')


@pytest.mark.parametrize('reported_usage',[None,{'prompt_tokens':10,'completion_tokens':0,'total_tokens':10}])
def test_http_429_saves_numeric_business_code_and_known_or_unknown_usage_without_error_text(tmp_path,monkeypatch,reported_usage):
    cfg,d=prepared(tmp_path,monkeypatch);secret='synthetic-error-secret';requests=[]
    def handle(request):
        requests.append(request)
        return httpx.Response(429,json={'error':{'code':'1113','message':secret},'usage':reported_usage},request=request)
    real=httpx.Client
    monkeypatch.setattr(probe,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(probe,'credential',lambda *args:secret)
    result=probe.run(d)
    assert result['stopped_on_error'] and len(requests)==1
    diagnostic=json.loads(next(d.glob('*_http_error.json')).read_text())
    assert diagnostic['business_error_code']=='1113' and len(diagnostic['response_sha256'])==64
    assert all(secret not in p.read_text() for p in d.glob('*.json'))
    with sqlite3.connect(cfg['ledger_path']) as db:
        actual=db.execute('SELECT actual FROM reservations').fetchone()[0]
        assert actual==(None if reported_usage is None else 10)


def test_terminal_authorization_cannot_be_used_even_for_unsent_case(tmp_path,monkeypatch):
    _,d=prepared(tmp_path,monkeypatch)
    p=d/'authorization.json';auth=json.loads(p.read_text());auth['terminal_result']='stopped_http_429'
    p.write_text(json.dumps(auth))
    with pytest.raises(spending.SpendingBlocked,match='terminated'):probe.authorize_request(d,'native_echo_teacher')
    assert not (tmp_path/'ledger.sqlite').exists()


def key_rotation_with_hold(tmp_path,monkeypatch):
    from industrial_agent.spending_reconciliation import retained_429_snapshot
    cfg,d=prepared(tmp_path,monkeypatch,max_calls=1)
    # Synthetic legacy failure, independent of this newly approved plan.
    r=spending._reserve_controlled(cfg,MODELS['experts'],1500,2048,[],{'max_tokens':2048},
        purpose='judge',request_scope='synthetic_legacy')
    spending.settle(r,None,429,failure_reason='RuntimeError')
    with sqlite3.connect(cfg['ledger_path']) as db:snapshot=retained_429_snapshot(db,cfg)
    p=d/'authorization.json';auth=json.loads(p.read_text());plan=json.loads((d/'plan.json').read_text())
    auth['retained_legacy_halt']=snapshot
    auth['reservation_limit']=plan['cases'][0]['reservation_units']
    p.write_text(json.dumps(auth))
    return cfg,d,r


def test_new_key_single_probe_retains_old_cost_and_business_halt(tmp_path,monkeypatch):
    cfg,d,old=key_rotation_with_hold(tmp_path,monkeypatch);requests,_=transport(monkeypatch)
    result=probe.run(d)
    assert result['paid_attempts']==1 and not result['stopped_on_error'] and len(requests)==1
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT actual,status FROM reservations WHERE id=?',(old['id'],)).fetchone()==(None,'http_429')
        assert db.execute('SELECT COUNT(*) FROM halted_batches').fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==2
        assert db.execute('SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) FROM reservations').fetchone()[0]>old['reserved_tokens']
    with pytest.raises(spending.SpendingBlocked):probe.run(d)
    assert len(requests)==1
    assert json.loads((tmp_path/'control.json').read_text())==cfg


@pytest.mark.parametrize('change',['no_approval','multi_call','expanded_allowance','changed_snapshot','missing_receipt','other_failure'])
def test_retained_holds_exception_cannot_expand_scope_or_hide_changed_history(tmp_path,monkeypatch,change):
    cfg,d,old=key_rotation_with_hold(tmp_path,monkeypatch)
    p=d/'authorization.json';auth=json.loads(p.read_text())
    if change=='no_approval':auth['approved']=False
    if change=='multi_call':auth['max_calls']=2
    if change=='expanded_allowance':auth['reservation_limit']+=100
    if change=='changed_snapshot':auth['retained_legacy_halt']['reserved_units_retained']=0
    if change=='missing_receipt':(Path(cfg['receipt_directory'])/(old['id']+'_settled.json')).unlink()
    if change=='other_failure':
        with sqlite3.connect(cfg['ledger_path']) as db:db.execute("UPDATE reservations SET status='unknown_response' WHERE id=?",(old['id'],))
    p.write_text(json.dumps(auth))
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_experts')
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==1


def test_one_call_key_probe_still_respects_shared_batch_funds(tmp_path,monkeypatch):
    cfg,d,old=key_rotation_with_hold(tmp_path,monkeypatch)
    # First reserve remains fully charged against the conservative batch allowance.
    cfg['batch_token_limit']=old['reserved_tokens']+10
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'native_echo_experts')


def test_each_explicit_probe_preparation_has_its_own_immutable_session(tmp_path,monkeypatch):
    _,first=prepared(tmp_path,monkeypatch)
    probe.prepare(tmp_path/'second')
    a=json.loads((first/'plan.json').read_text());b=json.loads((tmp_path/'second/plan.json').read_text())
    assert a['probe_session_id']!=b['probe_session_id']
    assert {k:v for k,v in a.items() if k!='probe_session_id'}=={k:v for k,v in b.items() if k!='probe_session_id'}
