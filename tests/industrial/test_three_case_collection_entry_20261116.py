import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('three_collection_test',ROOT/'scripts/industrial/run_three_case_revision_20261116.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def test_original_batches_must_close_before_revision_prepare(monkeypatch,tmp_path):
    monkeypatch.setattr(m.prepared,'check',lambda:{})
    monkeypatch.setattr(m,'PARENT',tmp_path)
    monkeypatch.setattr(m,'OUT',tmp_path/'new_collection')
    (tmp_path/'manifest.json').write_text('{"files":{}}')
    with pytest.raises(FileNotFoundError):m.prepare()
    assert not (tmp_path/'new_collection').exists()

def test_started_revision_collection_cannot_replay(monkeypatch,tmp_path):
    monkeypatch.setattr(m,'check',lambda:{'cases':[]})
    monkeypatch.setattr(m,'OUT',tmp_path)
    (tmp_path/'execution_started.json').write_text('{}')
    with pytest.raises(AssertionError):m.teacher()

def test_provider_failure_stops_before_review_package(monkeypatch,tmp_path):
    monkeypatch.setattr(m,'check',lambda:{})
    monkeypatch.setattr(m,'OUT',tmp_path)
    (tmp_path/'report.json').write_text('{"not_executed":[],"results":[{"stop_reasons":["provider_error"]}]}')
    with pytest.raises(AssertionError):m.prepare_review()
    assert not (tmp_path/'OPERATION_CLOSED.json').exists()
