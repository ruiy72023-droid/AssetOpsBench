import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_delegation_handoff_calibration as cal,judge_nonfinish_protocol_v2 as proto
from tests.industrial.test_judge_protocol_validation import configured
GOLD=['acceptable','error','uncertain','acceptable','error','uncertain']


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(cal,'verify_prior',lambda:{'fixture':'verified'})
    d=tmp_path/'delegation_handoff';cp.prepare(d,delegation_handoff_calibration=True)
    a=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());template=json.loads((d/'authorization.json').read_text())
    a.update({k:template[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d


def transport(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(req):
        body=json.loads(req.content);seen.append(body);packet=json.loads(body['messages'][1]['content']);facts=proto.assess(packet);i=packet['row']-2000
        value={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':GOLD[i],'conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic local-only review response.'}
        if mode=='wrong' and i==1:value['verdict']='acceptable'
        if mode=='bad_ref':value['evidence_refs']=['invented']
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen


def test_six_cases_are_serial_and_gold_never_sent(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch);result=cp.run(d)
    assert len(seen)==6 and not result['stopped_on_error']
    assert [json.loads(x['messages'][1]['content'])['action'] for x in seen]==['delegate_monitoring','delegate_workorder','delegate_workorder','handoff','handoff','handoff']
    assert all('expected_verdict_local_only' not in x['messages'][1]['content'] and 'local_necessary_disposition' not in x['messages'][1]['content'] and x['max_tokens']==8192 for x in seen)
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==7


@pytest.mark.parametrize('mode,calls',[('wrong',2),('bad_ref',1),('bad_cash',1),('length',1)])
def test_any_error_stops_and_cannot_replay(tmp_path,monkeypatch,mode,calls):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==calls and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==calls


@pytest.mark.parametrize('change',['order','cash','count','output'])
def test_scope_and_budget_cannot_expand(tmp_path,monkeypatch,change):
    cfg,d=approved(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());case=plan['cases'][0]['case_id']
    if change=='order':case=plan['cases'][1]['case_id']
    if change=='cash':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if change=='count':a['max_calls']=7
    if change=='output':plan['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(plan))
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,case)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
