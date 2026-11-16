"""Mocked fixed3 v3 execution and gating. No real API requests."""
import json,sqlite3
from pathlib import Path
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_review_response_contract as c
from tests.industrial.test_judge_protocol_validation import configured,answer


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch)
    d=tmp_path/'response_v3';cp.prepare(d,response_calibration=True)
    auth=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text())
    template=json.loads((d/'authorization.json').read_text())
    auth.update({k:template[k] for k in ['plan_sha256','max_calls','reservation_limit']})
    auth['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny']
    (d/'authorization.json').write_text(json.dumps(auth));return cfg,d


def mock(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(request):
        body=json.loads(request.content);seen.append(body);value=answer(body);value['response_contract_id']=c.CONTRACT_ID
        if mode=='wrong_negative' and len(seen)==2:value['verdict']='acceptable'
        if mode=='bad_visibility':value['artifact_visibility']['unexpected']='actor_visible'
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=request,json={'id':'synthetic-v3','model':'deepseek-flash','usage':usage,
            'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(cp,'credential',lambda *args:'synthetic-secret')
    return seen


def test_exact_real_positive_then_negative_unknown_three_requests(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=mock(monkeypatch);plan=json.loads((d/'plan.json').read_text())
    assert plan['max_calls']==3 and len(plan['cases'])==3
    assert json.loads(plan['cases'][0]['body']['messages'][1]['content'])['row']==66
    assert [x['validation']['expected_calibration_verdict'] for x in plan['cases']]==['acceptable','error','uncertain']
    result=cp.run(d);assert len(seen)==3 and not result['stopped_on_error']
    assert all(b['max_tokens']==8192 and b['reasoning_effort']=='max' for b in seen)
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==4
        assert db.execute('SELECT reason FROM cash_halts').fetchone()[0]=='IncompleteResponseError'
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==3 and not cfg['paid_api_enabled']


@pytest.mark.parametrize('mode,calls',[('length',1),('wrong_negative',2),('bad_visibility',1),('bad_cash',1)])
def test_first_error_prevents_remaining_cases_and_paid_replay(tmp_path,monkeypatch,mode,calls):
    cfg,d=approved(tmp_path,monkeypatch);seen=mock(monkeypatch,mode);result=cp.run(d)
    assert result['stopped_on_error'] and len(seen)==calls
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==calls


@pytest.mark.parametrize('tamper',['order','expanded_calls','expanded_output','cash_reset'])
def test_no_out_of_order_budget_expansion_or_cash_reset(tmp_path,monkeypatch,tamper):
    cfg,d=approved(tmp_path,monkeypatch);seen=mock(monkeypatch);a=json.loads((d/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());case=p['cases'][0]['case_id']
    if tamper=='order':case=p['cases'][1]['case_id']
    if tamper=='expanded_calls':a['max_calls']=6
    if tamper=='expanded_output':p['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(p))
    if tamper=='cash_reset':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,case)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT count(*) FROM reservations').fetchone()[0]==1
    assert not seen
