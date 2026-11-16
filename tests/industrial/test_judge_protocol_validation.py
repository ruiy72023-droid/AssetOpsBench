"""Real network is replaced by MockTransport; test campaign stop/accounting."""
import json,hashlib,sqlite3,time
from pathlib import Path
import httpx
import pytest
from industrial_agent import contract_probe as cp,judge_protocol_validation as v,judge_review_protocol as p,spending,account_quota
from industrial_agent.spending_reconciliation import calibration_history_snapshot
from tests.industrial.test_spending import setup


def configured(tmp_path,monkeypatch):
    monkeypatch.setattr(account_quota,'credential_binding',lambda *args:{'fixture':'key'})
    cfg=setup(tmp_path,monkeypatch,account_quota_required=True,account_quota={'schema':'industrial_account_quota_v1','binding':{'fixture':'key'},'source':'user_confirmation','confirmation':'synthetic independent route remains unknown','overage':{'enabled':True,'max_extra_cny':None},'windows':{'five_hour':{'mode':'unlimited','limit_points':None},'weekly':{'mode':'unlimited','limit_points':None}},'route_overrides':{'deepseek-flash':{'account_entitlement':'unknown'}}},paid_api_enabled=False,max_calls=40,batch_token_limit=1000000,max_output_tokens=8192,max_input_bytes=64000,max_inflight=1,
        cash_budget_required_models=['deepseek-flash'],cash_budget={'id':'phase','model':'deepseek-flash','binding':{'fixture':'key'},'limit_micro_cny':5000000,
        'expires_unix':int(time.time())+3600,'authorization_reference':'test bounded original allowance','peak_prices_cny_per_million':{'input_miss':2,'input_hit':0.04,'output':8}})
    r=spending._reserve_controlled(cfg,'deepseek-flash',1000,8192,[],{'max_tokens':8192},purpose='judge_stage_probe',request_scope='old')
    spending.settle(r,{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},200,failure_reason='IncompleteResponseError')
    d=tmp_path/'campaign';cp.prepare(d,protocol_validation=True)
    a=json.loads((d/'authorization.json').read_text());a.update(approved=True,approval_reference='explicit synthetic test six calls')
    with sqlite3.connect(cfg['ledger_path']) as db:
        a['judge_history']=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True)
        used=db.execute('SELECT sum(usage_upper_micro) FROM cash_reservations').fetchone()[0]
    plan=json.loads((d/'plan.json').read_text());a['bounded_protocol_cash']={'allowance':'phase','retained_halt':'IncompleteResponseError','prior_usage_upper_micro':used,'campaign_cash_reservation_upper_micro':plan['cash_reservation_upper_micro_cny']}
    (d/'authorization.json').write_text(json.dumps(a));return cfg,d


def answer(body):
    packet=json.loads(body['messages'][1]['content']);f=p.assess_necessary_conditions(packet)
    return {'protocol_id':packet['protocol']['protocol_id'],'row':packet['row'],'goal_kind':packet['goal_kind'],
        'verdict':{'eligible_for_semantic_review':'acceptable','error':'error','uncertain':'uncertain'}[f['minimum_disposition']],
        'conditions':f['conditions'],'artifact_visibility':f['artifact_visibility'],
        'evidence_refs':sorted({'visible_state'}|{x for g in f['required_accept_ref_groups'] for x in g}),'reason':'Synthetic local test; not remote acceptance.'}


def mock(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(request):
        body=json.loads(request.content);seen.append(body);value=answer(body)
        if mode=='wrong_negative' and len(seen)==2:value['verdict']='acceptable'
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash_usage':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=request,json={'id':'synthetic','model':'deepseek-flash','usage':usage,
            'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(cp,'credential',lambda *args:'synthetic-secret')
    return seen


def test_fixed_six_serial_and_retained_halt_cash_old_receipts(tmp_path,monkeypatch):
    cfg,d=configured(tmp_path,monkeypatch);seen=mock(monkeypatch)
    before={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in Path(cfg['receipt_directory']).glob('*.json')}
    result=cp.run(d)
    assert len(seen)==6 and not result['stopped_on_error']
    assert [answer(b)['verdict'] for b in seen[:3]]==['acceptable','error','uncertain']
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==7
        assert db.execute('SELECT reason FROM cash_halts').fetchone()[0]=='IncompleteResponseError'
        assert db.execute('SELECT sum(usage_upper_micro) FROM cash_reservations').fetchone()[0]==7*280
    assert all(hashlib.sha256((Path(cfg['receipt_directory'])/n).read_bytes()).hexdigest()==h for n,h in before.items())
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==6 and cfg['paid_api_enabled'] is False


@pytest.mark.parametrize('mode,calls',[('wrong_negative',2),('length',1),('bad_cash_usage',1)])
def test_first_semantic_transport_or_financial_error_stops_without_retry(tmp_path,monkeypatch,mode,calls):
    cfg,d=configured(tmp_path,monkeypatch);seen=mock(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==calls and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==calls


@pytest.mark.parametrize('tamper',['cash_used','approval','expires','body','order','history','cash_allowance','cash_limit'])
def test_tampered_or_out_of_order_authorization_cannot_reserve(tmp_path,monkeypatch,tamper):
    cfg,d=configured(tmp_path,monkeypatch);seen=mock(monkeypatch);path=d/'authorization.json';a=json.loads(path.read_text());plan=json.loads((d/'plan.json').read_text());case_id=plan['cases'][0]['case_id']
    if tamper=='cash_used':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if tamper=='approval':a['approved']=False
    if tamper=='expires':a['expires_unix']=0
    if tamper=='history':a['judge_history']['reservations']=[]
    if tamper=='cash_allowance':a['bounded_protocol_cash']['allowance']='refill'
    if tamper=='cash_limit':a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=1
    if tamper=='body':plan['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(plan))
    if tamper=='order':case_id=plan['cases'][3]['case_id']
    path.write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,case_id)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==1
    assert not seen


def test_unknown_independent_account_still_blocks_ordinary_judge(tmp_path,monkeypatch):
    cfg,d=configured(tmp_path,monkeypatch)
    with pytest.raises(spending.SpendingBlocked,match='independent Judge'):
        account_quota.quote(cfg,'deepseek-flash',1000,8192,purpose='judge')
    assert account_quota.quote(cfg,'deepseek-flash',1000,8192,purpose='judge_stage_probe')==[]
