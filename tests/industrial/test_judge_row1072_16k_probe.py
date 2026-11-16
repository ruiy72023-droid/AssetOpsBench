import json,shutil,sqlite3
from pathlib import Path
import httpx,pytest
from industrial_agent import contract_probe as cp,spending,judge_nonfinish_protocol_v4 as proto
from tests.industrial.test_judge_protocol_validation import configured

def setup_probe(tmp_path,monkeypatch):
 cfg,legacy=configured(tmp_path,monkeypatch);old=json.loads(Path('artifacts/industrial/candidate_action_audit_20261109/receipt_verified_summary.json').read_text());rid=next(x['reservation_id'] for x in old['rows'] if x['row']==1072);real=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')/(rid+'_settled.json');shutil.copy(real,Path(cfg['receipt_directory'])/real.name)
 d=tmp_path/'once';cp.prepare(d,row1072_16k=True);a=json.loads((legacy/'authorization.json').read_text());p=json.loads((d/'plan.json').read_text());t=json.loads((d/'authorization.json').read_text());a.update({k:t[k] for k in ('plan_sha256','max_calls','reservation_limit')});a['bounded_protocol_cash']['campaign_cash_reservation_upper_micro']=p['cash_reservation_upper_micro_cny'];(d/'authorization.json').write_text(json.dumps(a));return cfg,d

def mocked(monkeypatch,kind):
 seen=[];real=httpx.Client
 def handle(req):
  body=json.loads(req.content);seen.append(body);p=json.loads(body['messages'][1]['content']);value={'protocol_id':p['protocol']['id'],'row':p['row'],'action':p['action'],'verdict':'acceptable','conditions':proto.assess(p)['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic fixture, no dataset acceptance.'};usage={'prompt_tokens':100,'completion_tokens':10,'total_tokens':110}
  return httpx.Response(200,request=req,json={'id':'fixture','model':'deepseek-flash','usage':usage,'choices':[{'index':0,'finish_reason':'length' if kind=='length' else 'stop','message':{'role':'assistant','content':json.dumps(value)}}]})
 monkeypatch.setattr(cp,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}));monkeypatch.setattr(cp,'credential',lambda *args:'mock-secret');return seen

@pytest.mark.parametrize('kind',['stop','length'])
def test_exact_once_and_no_replay(tmp_path,monkeypatch,kind):
 cfg,d=setup_probe(tmp_path,monkeypatch);seen=mocked(monkeypatch,kind);result=cp.run(d);assert len(seen)==1 and seen[0]['max_tokens']==16384 and cfg['max_output_tokens']==8192;assert result['stopped_on_error']==(kind=='length')
 with pytest.raises(spending.SpendingBlocked):cp.run(d)

def test_expand_cap_or_calls_rejected(tmp_path,monkeypatch):
 cfg,d=setup_probe(tmp_path,monkeypatch);a=json.loads((d/'authorization.json').read_text());a['max_calls']=2;(d/'authorization.json').write_text(json.dumps(a));p=json.loads((d/'plan.json').read_text())
 with pytest.raises(spending.SpendingBlocked):cp.authorize_request(d,p['cases'][0]['case_id'])
 with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==1
