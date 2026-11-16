import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_reason_v4_sample as sample,judge_review_response_contract as rc
from tests.industrial.test_judge_protocol_validation import configured,answer


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(sample,'verify_history',lambda:{'fixture':'verified'})
    d=tmp_path/'v4_sample';cp.prepare(d,reason_v4_sample=True)
    a=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());template=json.loads((d/'authorization.json').read_text())
    a.update({k:template[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d


def mock(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(req):
        body=json.loads(req.content);seen.append(body);value=answer(body);value['response_contract_id']=rc.CONTRACT_ID;value['reason']='x'*(801 if mode=='too_long' else 414)
        if mode=='bad_reference':value['evidence_refs']=['invented']
        if mode=='finding':value['verdict']='uncertain'
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=req,json={'id':'synthetic','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen


def test_one_request_reason_414_allowed_no_replay(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=mock(monkeypatch);result=cp.run(d)
    assert len(seen)==1 and not result['stopped_on_error']
    assert json.loads(seen[0]['messages'][1]['content'])['row']==133 and '"maxLength": 800' in seen[0]['messages'][0]['content']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==2


@pytest.mark.parametrize('mode',['too_long','bad_reference','finding','bad_cash','length'])
def test_errors_stop_and_keep_ledger(tmp_path,monkeypatch,mode):
    cfg,d=approved(tmp_path,monkeypatch);seen=mock(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==1 and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==1


@pytest.mark.parametrize('tamper',['count','cash','output'])
def test_no_expanded_authorization_or_reset(tmp_path,monkeypatch,tamper):
    cfg,d=approved(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text())
    if tamper=='count':a['max_calls']=2
    if tamper=='cash':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if tamper=='output':p['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(p))
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
