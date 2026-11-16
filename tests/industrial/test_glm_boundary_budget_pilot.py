import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import httpx
import pytest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('boundary_pilot',ROOT/'scripts/industrial/run_glm_boundary_budget_pilot.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/reconstructed_envelopes_candidate_20261112.sqlite'
JOURNAL=Path('/opt/data/private/industrial-persistent/api-spending/controlled_20261105_v1')

def setup(tmp_path,monkeypatch,handler,role='coordinator'):
 directory=tmp_path/'pilot';m.prepare(directory)
 plan=json.loads((directory/'plan.json').read_text());cfg=json.loads((directory/'pilot_control.json').read_text())
 ledger=tmp_path/'ledger.sqlite';shutil.copyfile(BASE,ledger);journal=tmp_path/'receipts';shutil.copytree(JOURNAL,journal)
 cfg.update(ledger_path=str(ledger),receipt_directory=str(journal))
 trace=tmp_path/(role+'.api.jsonl');policy_path=directory/'scope_policy.json';policy=json.loads(policy_path.read_text())
 policy['allowed_exact_scopes'][m.ROLES.index(role)]['request_scope']=str(trace.resolve());policy_path.write_text(json.dumps(policy,ensure_ascii=False,indent=2)+'\n');cfg['recovered_scope_policy']['sha256']=m.fh(policy_path)
 cls=httpx.Client;monkeypatch.setattr(m.httpx,'Client',lambda **kwargs:cls(transport=httpx.MockTransport(handler),trust_env=False))
 monkeypatch.setattr(m,'credential',lambda model:'FAKE_KEY')
 return m.ScopedProvider(role,trace,cfg,plan,directory),plan,ledger

def test_provider_preserves_response_and_stops_duplicate(tmp_path,monkeypatch):
 def respond(request):
  body=json.loads(request.content)
  return httpx.Response(200,json={'model':body['model'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'{"action":"handoff"}'}}],
    'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}})
 provider,plan,ledger=setup(tmp_path,monkeypatch,respond)
 messages=[{'role':'user','content':'synthetic'}]
 message,usage=provider.chat(messages,_purpose='teacher_coordinator',_task_scope=plan['task_scope'],max_tokens=512)
 assert message['content'] and usage['total_tokens']==30
 assert len(list(provider.artifact.glob('*_response.json')))==1
 with pytest.raises(m.SpendingBlocked):provider.chat(messages,_purpose='teacher_coordinator',_task_scope=plan['task_scope'],max_tokens=512)
 with sqlite3.connect(ledger) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==115

def test_provider_rejects_wrong_scope_without_request(tmp_path,monkeypatch):
 seen=[]
 provider,plan,ledger=setup(tmp_path,monkeypatch,lambda request:seen.append(1))
 with pytest.raises(m.SpendingBlocked):provider.chat([{'role':'user','content':'x'}],_purpose='teacher_coordinator',_task_scope='wrong',max_tokens=512)
 assert not seen
 with sqlite3.connect(ledger) as db:assert db.execute('select count(*) from reservations').fetchone()[0]==114

def test_expert_default_cap_is_sent_explicitly(tmp_path,monkeypatch):
 seen=[]
 def respond(request):
  body=json.loads(request.content);seen.append(body['max_tokens'])
  return httpx.Response(200,json={'model':body['model'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'{}'}}],
    'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}})
 provider,plan,_=setup(tmp_path,monkeypatch,respond,role='workorder')
 provider.chat([{'role':'user','content':'synthetic'}],_purpose='expert_workorder',_task_scope=plan['task_scope'])
 assert seen==[2048]


def test_explicit_candidate_budget_is_frozen_without_changing_default(tmp_path):
 original=ROOT/'configs/industrial/controlled_budget_20261105.yaml'
 before=original.read_bytes()
 candidate=ROOT/'configs/industrial/controlled_teacher_calibration_20261113.yaml'
 directory=tmp_path/'candidate'
 m.prepare(directory,run_id='env_boundary_budget_pilot_candidate_test',
           case_id='recollect_v2_9_0_approved',budget_path=candidate)
 plan=json.loads((directory/'plan.json').read_text())
 assert plan['public']['task_id']=='recollect_v2_9_0_approved'
 assert plan['run_id']=='env_boundary_budget_pilot_candidate_test'
 assert plan['role_max_tokens']=={'coordinator':2048,'expert':2048}
 assert plan['budget_sha256']==m.fh(candidate)
 assert original.read_bytes()==before


def test_unfrozen_output_cap_cannot_send_or_reserve(tmp_path,monkeypatch):
 seen=[]
 provider,plan,ledger=setup(tmp_path,monkeypatch,lambda request:seen.append(1))
 with pytest.raises(m.SpendingBlocked):
  provider.chat([{'role':'user','content':'synthetic'}],_purpose='teacher_coordinator',
                _task_scope=plan['task_scope'],max_tokens=2048)
 assert not seen
 with sqlite3.connect(ledger) as db:
  assert db.execute('select count(*) from reservations').fetchone()[0]==114


def test_expert_default_uses_the_explicitly_frozen_candidate_cap(tmp_path,monkeypatch):
 seen=[]
 def respond(request):
  body=json.loads(request.content);seen.append(body['max_tokens'])
  return httpx.Response(200,json={'model':body['model'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'{}'}}],
    'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}})
 original,plan,_=setup(tmp_path,monkeypatch,respond,role='workorder')
 plan['role_max_tokens']['expert']=4096
 provider=m.ScopedProvider('workorder',original.trace,original.cfg,plan,original.artifact)
 provider.chat([{'role':'user','content':'synthetic'}],_purpose='expert_workorder',_task_scope=plan['task_scope'])
 assert seen==[4096]


def test_common_calibration_freezes_original_train_fixture(tmp_path):
 dataset=ROOT/'data/industrial/benchmark_v4'
 tasks=list(map(json.loads,(dataset/'private.jsonl').read_text().splitlines()))
 task=next(x for x in tasks if x['split']=='train')
 directory=tmp_path/'common'
 m.prepare(directory,case_id=task['task_id'],dataset_path=dataset,
           budget_path=ROOT/'configs/industrial/controlled_teacher_calibration_v2_20261113.yaml',
           allow_workorder=True)
 plan=json.loads((directory/'plan.json').read_text())
 assert plan['private']==task and plan['allow_synthetic_workorder_effects']
 assert plan['role_max_tokens']=={'coordinator':2048,'expert':4096}


def test_calibration_never_admits_dev_or_test(tmp_path):
 dataset=ROOT/'data/industrial/benchmark_v4'
 tasks=list(map(json.loads,(dataset/'private.jsonl').read_text().splitlines()))
 for split in ['dev','test']:
  task=next(x for x in tasks if x['split']==split)
  with pytest.raises(ValueError,match='dev/test stay reserved'):
   m.prepare(tmp_path/split,case_id=task['task_id'],dataset_path=dataset)
