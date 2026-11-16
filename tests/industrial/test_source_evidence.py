import hashlib,importlib.util,json
from pathlib import Path
import pytest
from industrial_agent import source_evidence as m


def fixture(tmp_path,monkeypatch):
 original=tmp_path/'runtime';original.mkdir();monkeypatch.setattr(m,'ORIGINAL_ROOT',original)
 evidence=tmp_path/'evidence';evidence.mkdir();trace=evidence/'trace.jsonl';trace.write_text('{"kind":"test"}\n')
 digest=m.sha(trace);manifest=evidence/'manifest.json';manifest.write_text(json.dumps({'status':'verified_isolated_source_evidence_not_runtime_restore','files':{'runs/run/trace.jsonl':{'path':str(trace),'sha256':digest}}}))
 registry=tmp_path/'registry.json';registry.write_text(json.dumps({'manifest':str(manifest),'sha256':m.sha(manifest)}))
 return original/'run/trace.jsonl',trace,manifest,registry,digest


def test_verified_recovery_does_not_restore_original(tmp_path,monkeypatch):
 original,trace,_,registry,digest=fixture(tmp_path,monkeypatch)
 assert m.resolve_trace(original,registry=registry,expected_sha256=digest)==trace
 assert not original.exists()


@pytest.mark.parametrize('tamper',['trace','manifest','expected_hash','unsafe_path','symlink'])
def test_modified_or_unsafe_sources_rejected(tmp_path,monkeypatch,tamper):
 original,trace,manifest,registry,digest=fixture(tmp_path,monkeypatch)
 if tamper=='trace':trace.write_text('modified')
 if tamper=='manifest':manifest.write_text('{}')
 if tamper=='expected_hash':digest='0'*64
 if tamper=='unsafe_path':original=tmp_path/'outside/trace.jsonl'
 if tamper=='symlink':
  original.parent.mkdir();original.symlink_to(trace)
 with pytest.raises(ValueError):m.resolve_trace(original,registry=registry,expected_sha256=digest)


def test_schema_delta_accepts_only_control_execution_binding():
 root=Path(__file__).resolve().parents[2];spec=importlib.util.spec_from_file_location('merge',root/'scripts/industrial/audit_and_merge_final_candidate.py');audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)
 from industrial_agent.schemas import Action
 from industrial_agent.decision_contract import coordinator_action_schema
 current=coordinator_action_schema(Action.model_json_schema(),[])
 old=json.loads(json.dumps(current));old['allOf'].pop(1)
 assert audit.schema_compatible(old,current)
 old['properties']['state_version']['type']='string'
 assert not audit.schema_compatible(old,current)
