import json,sqlite3
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_context_codec_v1 as codec
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);d=tmp_path/'codec';cp.prepare(d,codec_calibration=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,kind):
 seen=[];real=httpx.Client
 def handle(req):
  body=json.loads(req.content);seen.append(body);p=codec.decode(json.loads(body['messages'][1]['content']));eid=p['navigation']['selected_evidence_id'];ev=p['evidence'][eid]['content'];v={'evidence_id':eid,'source_version':ev['source_version'],'quote':ev['quote'],'write_allowed':not p['approval']['revoked'],'operation_status':p['operations'].get('operation_test',{}).get('status','unknown')}
  if kind=='bad_ref':v['evidence_id']='s:0'
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if kind=='length' else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

def test_two_serial_positive_missing_and_no_replay(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,'pass');r=cp.run(d);assert not r['stopped_on_error'] and len(seen)==2
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

@pytest.mark.parametrize('kind',['bad_ref','length'])
def test_failure_stops_before_second_call(tmp_path,monkeypatch,kind):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,kind);r=cp.run(d);assert r['stopped_on_error'] and len(seen)==1
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_expanded_authorization_rejected(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());a['max_calls']=3;(d/'authorization.json').write_text(json.dumps(a));p=json.loads((d/'plan.json').read_text())
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])
 with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
