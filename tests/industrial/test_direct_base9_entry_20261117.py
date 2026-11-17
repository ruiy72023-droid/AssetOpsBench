import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
def module():
 spec=importlib.util.spec_from_file_location('formal_entry',ROOT/'scripts/industrial/run_formal_guard7_base9_20261117.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def test_formal_entry_freezes_thinking_and_restores_backend(tmp_path,monkeypatch):
 import industrial_agent.backends as backends
 m=module();original=backends.LocalHTTPBackend
 monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(ROOT/'configs/industrial/normal_no_progress7_handoff_candidate_20261117.yaml'))
 monkeypatch.setattr(m.driver,'require_grant',lambda *a:{'split':'dev','model_kind':'untrained_base','cases':[{}]*9,'coordinator_generation_options':{'enable_thinking':True}})
 def fake(*a):
  backend=backends.LocalHTTPBackend('Qwen3-4B:base','http://127.0.0.1:18081/v1',tmp_path/'local.jsonl')
  assert backend.generation_options=={'enable_thinking':True}
  raise RuntimeError('mock stop; no model or network')
 monkeypatch.setattr(m.driver,'execute',fake)
 with pytest.raises(RuntimeError,match='mock stop'):m.execute(tmp_path,tmp_path/'grant.json')
 assert backends.LocalHTTPBackend is original

def test_formal_entry_rejects_train_scope_before_execution(tmp_path,monkeypatch):
 m=module();monkeypatch.setattr(m.driver,'require_grant',lambda *a:{'split':'train','model_kind':'local_development','cases':[{}]*2,'coordinator_generation_options':{'enable_thinking':True}})
 monkeypatch.setattr(m.driver,'execute',lambda *a:pytest.fail('wrong scope must not execute'))
 with pytest.raises(AssertionError):m.execute(tmp_path,tmp_path/'grant.json')
