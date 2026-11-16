import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_nonfinish_calibration_v2 as cal,judge_nonfinish_protocol_v2 as proto
from tests.industrial.test_judge_protocol_validation import configured


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(cal,'verify_prior',lambda:{'old_failed_body_sha256':'distinct_old_body'})
    d=tmp_path/'nonfinish_v2';cp.prepare(d,nonfinish_calibration_v2=True)
    a=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());template=json.loads((d/'authorization.json').read_text())
    a.update({k:template[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d


def transport(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(req):
        body=json.loads(req.content);seen.append(body);packet=json.loads(body['messages'][1]['content']);facts=proto.assess(packet)
        verdict={'eligible_for_semantic_review':'acceptable','error':'error','uncertain':'uncertain'}[facts['minimum_disposition']]
        value={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'Local synthetic fixture response.'}
        if packet['action']=='verify_operation':value['evidence_refs'].append('operation:op_fixture')
        if mode=='wrong' and len(seen)==2:value['verdict']='acceptable'
        if mode=='bad_ref':value['evidence_refs']=['invented']
        if mode=='v1_misinterpretation':value['conditions']['verification_query_available']='unknown';value['verdict']='uncertain'
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen


def test_three_cases_and_serial_history(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch);result=cp.run(d)
    assert len(seen)==3 and not result['stopped_on_error']
    assert all('expected_verdict_local_only' not in x['messages'][1]['content'] and x['max_tokens']==8192 for x in seen)
    assert 'prior count is exactly zero' in seen[0]['messages'][0]['content']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==4


@pytest.mark.parametrize('mode,calls',[('wrong',2),('bad_ref',1),('bad_cash',1),('length',1),('v1_misinterpretation',1)])
def test_first_error_stops_no_retry(tmp_path,monkeypatch,mode,calls):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==calls and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==calls


@pytest.mark.parametrize('change',['order','cash','count','output'])
def test_no_scope_or_budget_bypass(tmp_path,monkeypatch,change):
    cfg,d=approved(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());case=plan['cases'][0]['case_id']
    if change=='order':case=plan['cases'][1]['case_id']
    if change=='cash':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if change=='count':a['max_calls']=4
    if change=='output':plan['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(plan))
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,case)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
