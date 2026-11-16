import importlib.util
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import httpx
import pytest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('recovered_glm_probe',ROOT/'scripts/industrial/run_recovered_glm_probe.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
SOURCE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/glm_probe_20261112'
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/reconstructed_envelopes_candidate_20261112.sqlite'
JOURNAL=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')
CONTROL_SNAPSHOT=ROOT/'artifacts/industrial/deepseek_budget_renewal_20261113/control.before.json'


def fixture(tmp_path, monkeypatch):
 directory=tmp_path/'probe';directory.mkdir()
 for name in ('plan.json','probe_control.json','authorization.json'):shutil.copyfile(SOURCE/name,directory/name)
 # The real authorization is deliberately short-lived; mock a time inside its
 # validity window rather than silently renewing the original authorization.
 auth=json.loads((directory/'authorization.json').read_text())
 cfg=json.loads((directory/'probe_control.json').read_text())
 policy=json.loads(Path(cfg['recovered_scope_policy']['path']).read_text())
 monkeypatch.setattr(module.time,'time',lambda: min(auth['expires_unix'],policy['expires_unix'])-1)
 ledger=tmp_path/'ledger.sqlite';shutil.copyfile(BASE,ledger)
 journal=tmp_path/'receipts';shutil.copytree(JOURNAL,journal)
 # Replay mocks against the exact historical control bytes, independently of
 # the live project's later authorized budget changes. Never change the runner
 # or original authorization to allow an obsolete probe to run against live state.
 plan=json.loads((directory/'plan.json').read_text())
 historical_control=tmp_path/'historical_control.json';shutil.copyfile(CONTROL_SNAPSHOT,historical_control)
 assert hashlib.sha256(historical_control.read_bytes()).hexdigest()==plan['previous_control_sha256']
 def fixture_path(*args,**kwargs):
  path=Path(*args,**kwargs)
  return historical_control if path==Path('/opt/data/private/industrial-persistent/api_spending_control.json') else path
 monkeypatch.setattr(module,'Path',fixture_path)
 return directory,ledger,journal


def test_two_exact_glm_requests_via_mock_and_no_historic_replay(tmp_path,monkeypatch):
 directory,ledger,journal=fixture(tmp_path,monkeypatch);seen=[]
 def handle(request):
  body=json.loads(request.content);seen.append(body['model'])
  data={'model':body['model'],'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'id':'call1','type':'function','function':{'name':'synthetic_echo','arguments':'{"value":7}'}}]}}], 'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}}
  return httpx.Response(200,json=data)
 factory=lambda:httpx.Client(transport=httpx.MockTransport(handle),trust_env=False)
 result=module.execute(directory,client_factory=factory,key_provider=lambda _: 'FAKE_TEST_KEY',ledger_override=ledger,journal_override=journal,skip_started=True)
 assert seen==['glm-5.3-flash','glm-5.3'] and all(x['status']=='observed_smoke_pass' for x in result['rows'])
 with sqlite3.connect(ledger) as db:assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==116
 assert result['ordinary_paid_enabled'] is False


def test_first_http_error_stops_and_preserves_unknown_usage(tmp_path,monkeypatch):
 directory,ledger,journal=fixture(tmp_path,monkeypatch);seen=[]
 def handle(request):seen.append(1);return httpx.Response(429,json={'error':{'code':'429'}})
 factory=lambda:httpx.Client(transport=httpx.MockTransport(handle),trust_env=False)
 result=module.execute(directory,client_factory=factory,key_provider=lambda _: 'FAKE_TEST_KEY',ledger_override=ledger,journal_override=journal,skip_started=True)
 assert len(seen)==1 and result['stopped_on_error'] and result['rows'][0]['usage'] is None
 with sqlite3.connect(ledger) as db:assert db.execute("SELECT COUNT(*) FROM reservations WHERE status='http_429'").fetchone()[0]==3


def test_changed_control_still_rejects_historical_probe(tmp_path,monkeypatch):
 directory,ledger,journal=fixture(tmp_path,monkeypatch)
 # This is the isolated fixture path, not the actual project control.
 original=module.Path('/opt/data/private/industrial-persistent/api_spending_control.json')
 assert original.is_relative_to(tmp_path)
 original.write_text('{}')
 with pytest.raises(module.SpendingBlocked,match='project spending control changed'):
  module.reviewed(directory,ledger_override=ledger,journal_override=journal)
