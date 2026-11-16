import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_nonfinish_v3_probe as probe,judge_nonfinish_protocol_v3 as proto
from tests.industrial.test_judge_protocol_validation import configured


def approved(tmp_path,monkeypatch):
    cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(probe,'verify_prior',lambda:{'old_failed_body_sha256':'distinct_old_body'})
    d=tmp_path/'v3';cp.prepare(d,nonfinish_v3_probe=True)
    a=json.loads((legacy/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text());template=json.loads((d/'authorization.json').read_text())
    a.update({k:template[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=plan['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d


def transport(monkeypatch,mode=None):
    seen=[];real=httpx.Client
    def handle(req):
        body=json.loads(req.content);seen.append(body);packet=json.loads(body['messages'][1]['content']);facts=proto.assess(packet)
        value={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':'uncertain','conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'Permissions and approval evidence are unavailable.'}
        if mode=='wrong':value['verdict']='acceptable'
        if mode=='bad_ref':value['evidence_refs']=['invented']
        if mode=='bad_conditions':value['conditions']['task_and_version_match']='unknown'
        usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
        if mode=='bad_cash':usage['prompt_cache_hit_tokens']=101
        return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
    monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen


def test_only_corrected_missing_evidence_case_no_replay(tmp_path,monkeypatch):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch);result=cp.run(d)
    assert len(seen)==1 and not result['stopped_on_error'] and seen[0]['max_tokens']==8192
    packet=json.loads(seen[0]['messages'][1]['content']);assert packet['row']==2002 and packet['protocol']['id']=='industrial_nonfinish_review_v3'
    assert 'expected_verdict_local_only' not in seen[0]['messages'][1]['content']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==2


@pytest.mark.parametrize('mode',['wrong','bad_ref','bad_conditions','bad_cash','length'])
def test_failure_stops_without_retry(tmp_path,monkeypatch,mode):
    cfg,d=approved(tmp_path,monkeypatch);seen=transport(monkeypatch,mode);result=cp.run(d)
    assert len(seen)==1 and result['stopped_on_error']
    with pytest.raises(spending.SpendingBlocked):cp.run(d)
    assert len(seen)==1


@pytest.mark.parametrize('change',['cash','count','output'])
def test_no_budget_or_scope_expansion(tmp_path,monkeypatch,change):
    cfg,d=approved(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());plan=json.loads((d/'plan.json').read_text())
    if change=='cash':a['bounded_protocol_cash']['prior_usage_upper_micro']=0
    if change=='count':a['max_calls']=2
    if change=='output':plan['cases'][0]['body']['max_tokens']=16384;(d/'plan.json').write_text(json.dumps(plan))
    (d/'authorization.json').write_text(json.dumps(a))
    with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,plan['cases'][0]['case_id'])
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
