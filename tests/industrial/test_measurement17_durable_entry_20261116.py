import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('measurement_durable_test',ROOT/'scripts/industrial/measurement17_durable_entry_20261116.py')
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def test_independent_grant_failure_precedes_writer_or_execution(monkeypatch,tmp_path):
    monkeypatch.setattr(m,'check',lambda: {})
    def reject(path):raise ValueError('Actual independent scope grant required')
    monkeypatch.setattr(m.measurement,'grant_check',reject)
    def forbidden(*args,**kwargs):pytest.fail('must not construct writer or execute')
    monkeypatch.setattr(m.durable,'DurableWriter',forbidden)
    monkeypatch.setattr(m.measurement,'execute',forbidden)
    with pytest.raises(ValueError,match='independent scope'):m.execute(tmp_path/'missing.json')

def test_changed_observer_source_blocks_before_execution(monkeypatch,tmp_path):
    import json
    monkeypatch.setattr(m,'OUT',tmp_path)
    monkeypatch.setattr(m.measurement,'verify_source',lambda:None)
    monkeypatch.setattr(m.measurement,'check',lambda:{'cases':[{}]*17})
    monkeypatch.setattr(m.measurement,'sha',lambda p:'current')
    (tmp_path/'manifest.json').write_text(json.dumps({'parent_manifest_sha256':'current','files':{'changed.py':'frozen'}}))
    with pytest.raises(AssertionError,match='changed.py'):m.check()
