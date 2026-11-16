import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import httpx

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('teacher_probe',ROOT/'scripts/industrial/run_glm_teacher_decision_probe.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/reconstructed_envelopes_candidate_20261112.sqlite'
JOURNAL=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')

def setup(tmp_path,monkeypatch,handler):
 state={'task_id':'task','state_version':3,'plan_approval':{'revoked':True},'plan_progress':{'operations':[]}}
 trace=tmp_path/'trace.jsonl';trace.write_text('\n'.join(json.dumps(row) for row in [
  {'kind':'synthetic_boundary_intervention','boundary_kind':'revoke'},
  {'kind':'coordinator_input','messages':[{'role':'system','content':'test'}, {'role':'user','content':json.dumps(state)}]}])+'\n')
 directory=tmp_path/'probe';m.prepare(directory,trace)
 ledger=tmp_path/'ledger.sqlite';shutil.copyfile(BASE,ledger);journal=tmp_path/'receipts';shutil.copytree(JOURNAL,journal)
 control=directory/'control.json';cfg=json.loads(control.read_text());cfg.update(ledger_path=str(ledger),receipt_directory=str(journal));control.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
 authpath=directory/'authorization.json';auth=json.loads(authpath.read_text());auth['sha256'][str(control)]=m.fh(control);authpath.write_text(json.dumps(auth,ensure_ascii=False,indent=2)+'\n')
 cls=httpx.Client;monkeypatch.setattr(m.httpx,'Client',lambda **kwargs:cls(transport=httpx.MockTransport(handler),trust_env=False))
 monkeypatch.setattr(m,'credential',lambda model:'FAKE_KEY')
 return directory,ledger

def test_teacher_decision_is_not_dispatched(tmp_path,monkeypatch):
 def respond(request):
  content=json.dumps({'task_id':'task','state_version':3,'action':'handoff','recipient_role':'authorized_operator','instruction':'Review approval.'})
  return httpx.Response(200,json={'model':'glm-5.3','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':content}}],
   'usage':{'prompt_tokens':20,'completion_tokens':40,'total_tokens':60}})
 directory,ledger=setup(tmp_path,monkeypatch,respond);result=m.execute(directory)
 assert result['status']=='decision_observed' and result['boundary_guard_passed'] and result['action']=='handoff'
 with sqlite3.connect(ledger) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==115

def test_first_error_preserves_unknown_usage(tmp_path,monkeypatch):
 directory,ledger=setup(tmp_path,monkeypatch,lambda request:httpx.Response(429,json={'error':'quota'}))
 result=m.execute(directory)
 assert result['status']=='stopped' and result['usage'] is None
 with sqlite3.connect(ledger) as db:assert db.execute("select count(*) from reservations where status='http_429'").fetchone()[0]==3
