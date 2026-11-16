import json,sqlite3
from pathlib import Path
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_delegate_material_v4_campaign as campaign,judge_nonfinish_protocol_v4 as proto
from industrial_agent.spending_reconciliation import calibration_history_snapshot
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);monkeypatch.setattr(campaign,'verify_old',lambda cfg:{'fixture':'preserved_failure'})
 d=tmp_path/'format';cp.prepare(d,delegate_material_v4='calibration');p=json.loads((d/'plan.json').read_text());a=json.loads((legacy/'authorization.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')})
 with sqlite3.connect(cfg['ledger_path']) as db:a['judge_history']=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True);used=db.execute('select sum(usage_upper_micro) from cash_reservations').fetchone()[0]
 a['bounded_protocol_cash'].update(prior_usage_upper_micro=used,campaign_cash_reservation_upper_micro=p['cash_reservation_upper_micro_cny']);(d/'authorization.json').write_text(json.dumps(a));return cfg,d,p

def mock(monkeypatch,p,mode):
 calls=[];real=httpx.Client
 def handle(request):
  i=len(calls);calls.append(request);case=p['cases'][i];packet=case['validation']['packet'];x={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':case['validation']['expected_local_only'],'conditions':proto.assess(packet)['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic fixture'};eid=case['validation']['required_evidence_id']
  if eid:x['evidence_refs'].append(eid)
  if mode=='extra':x['type']='json_object'
  if mode=='wrong' and i==1:x['verdict']='acceptable'
  return httpx.Response(200,request=request,json={'id':'mock','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if mode=='length' else 'stop','message':{'role':'assistant','content':json.dumps(x)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return calls

@pytest.mark.parametrize('mode,count',[('pass',5),('extra',1),('length',1),('wrong',2)])
def test_serial_and_stop(tmp_path,monkeypatch,mode,count):
 cfg,d,p=setup_probe(tmp_path,monkeypatch);calls=mock(monkeypatch,p,mode);r=cp.run(d);assert len(calls)==count and r['stopped_on_error']==(mode!='pass') and cfg['max_input_bytes']==64000
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_reject_out_of_order_and_expansion(tmp_path,monkeypatch):
 cfg,d,p=setup_probe(tmp_path,monkeypatch)
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][1]['case_id'])
 a=json.loads((d/'authorization.json').read_text());a['max_calls']=6;(d/'authorization.json').write_text(json.dumps(a))
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])

def test_sample_requires_independent_calibration(tmp_path,monkeypatch):
 monkeypatch.setattr(campaign,'verify_old',lambda cfg:{'fixture':'preserved_failure'})
 # Exercise missing calibration independently of already completed real campaigns.
 (tmp_path/'offline_plan.json').write_text(json.dumps({'cases':[]}))
 monkeypatch.setattr(campaign,'P',tmp_path)
 with pytest.raises((FileNotFoundError,spending.SpendingBlocked)):campaign.build_plan('sample')
