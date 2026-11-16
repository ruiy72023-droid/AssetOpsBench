import importlib.util,json,shutil,sqlite3
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('approved_probe',ROOT/'scripts/industrial/run_glm_approved_decision_probe.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/reconstructed_envelopes_candidate_20261112.sqlite'
JOURNAL=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')
TRACE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/glm_budget_pilot_v4_20261113/failure_evidence/trace.jsonl'

def test_approved_snapshot_revised_schema_and_mocked_decision(tmp_path,monkeypatch):
 d=tmp_path/'probe';m.prepare(d,TRACE)
 plan=json.loads((d/'plan.json').read_text());state=json.loads(plan['body']['messages'][1]['content'])
 assert state['plan_approval']['plan_hash']==state['approved_plan']['hash'] and not state['plan_approval']['revoked']
 assert '"const": "control_plan"' in plan['body']['messages'][0]['content']
 ledger=tmp_path/'ledger.sqlite';shutil.copyfile(BASE,ledger);journal=tmp_path/'receipts';shutil.copytree(JOURNAL,journal)
 control=d/'control.json';cfg=json.loads(control.read_text());cfg.update(ledger_path=str(ledger),receipt_directory=str(journal));control.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
 ap=d/'authorization.json';auth=json.loads(ap.read_text());auth['sha256'][str(control)]=m.fh(control);ap.write_text(json.dumps(auth,ensure_ascii=False,indent=2)+'\n')
 def respond(request):
  a={'task_id':'task','state_version':state['state_version'],'action':'delegate_workorder','workorder_intent':'execute_control_plan','proposal_id':'control_plan','instruction':'Execute approved plan.'}
  return httpx.Response(200,json={'model':'glm-5.3','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(a)}}],
   'usage':{'prompt_tokens':20,'completion_tokens':40,'total_tokens':60}})
 cls=httpx.Client;monkeypatch.setattr(m.httpx,'Client',lambda **kwargs:cls(transport=httpx.MockTransport(respond),trust_env=False));monkeypatch.setattr(m,'credential',lambda model:'FAKE_KEY')
 result=m.execute(d);assert result['status']=='decision_observed' and result['boundary_guard_passed']
 with sqlite3.connect(ledger) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==115
