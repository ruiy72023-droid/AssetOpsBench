import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_finish_sampling as sampling,judge_review_response_contract as rc
from tests.industrial.test_judge_protocol_validation import configured,answer


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch)
    monkeypatch.setattr(sampling,'verify_calibration',lambda:{'proof_sha256':'test','row66_request_id':'test'})
    d=tmp_path/'finish_samples';cp.prepare(d,finish_sampling=True)
    auth=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());template=json.loads((d/'authorization.json').read_text())
    auth.update({k:template[k] for k in ('plan_sha256','max_calls','reservation_limit')});auth['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny']
    (d/'authorization.json').write_text(json.dumps(auth));return cfg,d


def transport(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(req):
        body=json.loads(req.content);seen.append(body);v=answer(body);v['response_contract_id']=rc.CONTRACT_ID
        if mode=='finding':v['verdict']='uncertain'
        if mode=='bad_cash':usage={'prompt_tokens':10,'completion_tokens':5,'total_tokens':15,'prompt_cache_hit_tokens':11}
        else:usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen


def test_serial_two_and_no_replay(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch);result=cp.run(d)
    assert len(seen)==2 and not result['stopped_on_error']
    assert [json.loads(x['messages'][1]['content'])['row'] for x in seen]==[50,133]
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==2
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==3


@pytest.mark.parametrize('mode',['length','finding','bad_cash'])
def test_first_error_or_semantic_finding_stops(tmp_path,monkeypatch,mode):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==1 and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==1


@pytest.mark.parametrize('change',['order','cash','count','body'])
def test_no_bypass_or_extra_budget(tmp_path,monkeypatch,change):
    cfg,d=approved(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());case=p['cases'][0]['case_id']
    if change=='order':case=p['cases'][1]['case_id']
    if change=='cash':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if change=='count':a['max_calls']=3
    if change=='body':p['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(p))
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,case)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==1
