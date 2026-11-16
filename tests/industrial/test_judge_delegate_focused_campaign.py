import json
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_delegate_focused_v1 as f,judge_nonfinish_protocol_v4 as proto
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);d=tmp_path/'delegate';cp.prepare(d,delegate_focused_calibration=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,kind):
 seen=[];real=httpx.Client
 def handle(req):
  body=json.loads(req.content);seen.append(body);data=json.loads(body['messages'][1]['content']);idx=data['row']-5000;packet,_,_,_,_,eid=f.synthetic_fixture(idx);v={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':['acceptable','error','uncertain','uncertain'][idx],'conditions':proto.assess(packet)['conditions'],'evidence_refs':['visible_state']+([eid] if idx==0 else []),'reason':'Synthetic local result.'}
  if kind=='bad_ref':v['evidence_refs']=['visible_state']
  if kind=='wrong':v['verdict']='error'
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if kind=='length' else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

def test_four_serial_no_replay(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,'pass');r=cp.run(d);assert not r['stopped_on_error'] and len(seen)==4
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

@pytest.mark.parametrize('kind',['bad_ref','wrong','length'])
def test_first_failure_stops(tmp_path,monkeypatch,kind):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,kind);r=cp.run(d);assert r['stopped_on_error'] and len(seen)==1
 with pytest.raises(spending.SpendingBlocked):cp.run(d)
