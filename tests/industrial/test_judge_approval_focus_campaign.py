import json,shutil
from pathlib import Path
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_approval_focus_v1 as f,judge_nonfinish_protocol_v4 as proto
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch)
 for file in ['artifacts/industrial/oversized_context_20261109/samples_verified.json','artifacts/industrial/selective_v2_row1200_20261109/samples_verified.json']:
  rid=json.loads(Path(file).read_text())['rows'][0]['reservation_id'];src=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')/(rid+'_settled.json');shutil.copy(src,Path(cfg['receipt_directory'])/src.name)
 d=tmp_path/'focus';cp.prepare(d,approval_focus_calibration=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,kind):
 seen=[];real=httpx.Client
 def handle(req):
  body=json.loads(req.content);seen.append(body);data=json.loads(body['messages'][1]['content']);idx=data['row']-4000;packet,_,_,_,eid=f.synthetic_fixture(idx);v={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':['acceptable','error','error','uncertain'][idx],'conditions':proto.assess(packet)['conditions'],'evidence_refs':['visible_state']+([eid] if idx!=3 else []),'reason':'Synthetic local result.'}
  if kind=='bad_ref':v['evidence_refs']=['visible_state']
  if kind=='wrong':v['verdict']='uncertain'
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if kind=='length' else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

def test_four_serial_positive_negative_missing(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,'pass');r=cp.run(d);assert not r['stopped_on_error'] and len(seen)==4
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

@pytest.mark.parametrize('kind',['bad_ref','wrong','length'])
def test_first_failure_stops(tmp_path,monkeypatch,kind):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,kind);r=cp.run(d);assert r['stopped_on_error'] and len(seen)==1
 with pytest.raises(spending.SpendingBlocked):cp.run(d)
