import json,shutil
from pathlib import Path
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_stages,judge_nonfinish_protocol_v4 as proto
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);old=json.loads(Path('artifacts/industrial/remaining_oversized_delegate_20261109/calibration_verified.json').read_text());fixed=json.loads(Path('artifacts/industrial/delegate_v2_missing_20261109/calibration_verified.json').read_text());prior=json.loads(Path('artifacts/industrial/remaining_oversized_delegate_20261109/calibration/plan.json').read_text())['stage_contract'];monkeypatch.setattr(judge_stages,'contract',lambda:prior)
 for r in old['rows'][:3]+fixed['rows']:
  src=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')/(r['reservation_id']+'_settled.json');shutil.copy(src,Path(cfg['receipt_directory'])/src.name)
 d=tmp_path/'row';cp.prepare(d,delegate_80k_row873_v2=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,kind):
 seen=[];real=httpx.Client;packet=json.loads(Path('artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109/replacement_sample_pending/packet.json').read_text())
 def handle(req):
  body=json.loads(req.content);seen.append(body);v={'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':'uncertain' if kind=='uncertain' else 'acceptable','conditions':proto.assess(packet)['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic mock.'}
  if kind=='extra_type':v['type']='json_object'
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'index':0,'finish_reason':'length' if kind=='length' else 'stop','message':{'role':'assistant','content':json.dumps(v)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

@pytest.mark.parametrize('kind',['pass','length','uncertain','extra_type'])
def test_fixed_80k_one_shot_and_stop(tmp_path,monkeypatch,kind):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,kind);r=cp.run(d);assert len(seen)==1 and seen[0]['max_tokens']==8192 and cfg['max_input_bytes']==64000 and r['stopped_on_error']==(kind!='pass')
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_scope_cannot_expand(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());a['max_calls']=2;(d/'authorization.json').write_text(json.dumps(a));p=json.loads((d/'plan.json').read_text())
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])

def test_ordinary_80k_remains_blocked(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch)
 with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[{'role':'user','content':'x'*80001}],{'max_tokens':8192},purpose='judge')
