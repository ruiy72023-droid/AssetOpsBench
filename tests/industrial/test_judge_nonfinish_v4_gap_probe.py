import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_nonfinish_v4_probe as old,judge_nonfinish_protocol_v4 as proto
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(old,'verify_prior',lambda:{})
 d=tmp_path/'gap';cp.prepare(d,nonfinish_v4_gap=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,fail=False):
 seen=[];real=httpx.Client
 def handle(req):
  body=json.loads(req.content);seen.append(body);p=json.loads(body['messages'][1]['content']);v={'protocol_id':p['protocol']['id'],'row':p['row'],'action':p['action'],'verdict':'acceptable' if p['row']==2003 else 'error','conditions':proto.assess(p)['conditions'],'evidence_refs':['visible_state'],'reason':'Fixture evidence supports the judgment.'}
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if fail else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

def test_two_serial_cases_and_no_replay(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch);result=cp.run(d);assert not result['stopped_on_error'];assert [json.loads(x['messages'][1]['content'])['row'] for x in seen]==[2003,2004]
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_first_failure_prevents_second(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,True);result=cp.run(d);assert result['stopped_on_error'] and len(seen)==1
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_expanded_campaign_is_rejected(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());a['max_calls']=3;(d/'authorization.json').write_text(json.dumps(a));p=json.loads((d/'plan.json').read_text())
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])
 with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
