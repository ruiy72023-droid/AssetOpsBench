import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import httpx
import pytest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('cap_probe',ROOT/'scripts/industrial/run_glm_output_cap_probe.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/reconstructed_envelopes_candidate_20261112.sqlite'
JOURNAL=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')


def setup(tmp_path,monkeypatch,handler):
 directory=tmp_path/'probe';m.prepare(directory)
 ledger=tmp_path/'ledger.sqlite';shutil.copyfile(BASE,ledger)
 journal=tmp_path/'receipts';shutil.copytree(JOURNAL,journal)
 control=directory/'control.json';cfg=json.loads(control.read_text());cfg.update(ledger_path=str(ledger),receipt_directory=str(journal))
 control.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
 authpath=directory/'authorization.json';auth=json.loads(authpath.read_text());auth['sha256'][str(control)]=m.filehash(control)
 authpath.write_text(json.dumps(auth,ensure_ascii=False,indent=2)+'\n')
 client_class=httpx.Client
 monkeypatch.setattr(m.httpx,'Client',lambda **kwargs:client_class(transport=httpx.MockTransport(handler),trust_env=False))
 monkeypatch.setattr(m,'credential',lambda model:'FAKE_TEST_SECRET')
 return directory,ledger


def test_both_models_cap_and_duplicate_stop(tmp_path,monkeypatch):
 seen=[]
 def respond(request):
  body=json.loads(request.content);seen.append(body['model'])
  return httpx.Response(200,json={'model':body['model'],'choices':[{'finish_reason':'length','message':{'role':'assistant','content':'x'}}],
      'usage':{'prompt_tokens':10,'completion_tokens':64,'total_tokens':74,'completion_tokens_details':{'reasoning_tokens':50}}})
 directory,ledger=setup(tmp_path,monkeypatch,respond)
 rows=m.execute(directory)
 assert seen==m.MODELS and all(r['status']=='cap_boundary_observed' for r in rows)
 with sqlite3.connect(ledger) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==116
 with pytest.raises(m.SpendingBlocked,match='already started'):m.execute(directory)


def test_first_failure_stops_without_second_call(tmp_path,monkeypatch):
 seen=[]
 def respond(request):seen.append(1);return httpx.Response(429,json={'error':'quota'})
 directory,ledger=setup(tmp_path,monkeypatch,respond)
 rows=m.execute(directory)
 assert len(seen)==1 and rows[0]['status']=='stopped' and rows[0]['usage'] is None
 with sqlite3.connect(ledger) as db:assert db.execute("select count(*) from reservations where status='http_429'").fetchone()[0]==3
