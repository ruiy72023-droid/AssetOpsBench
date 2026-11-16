import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('quota_retry_test',ROOT/'scripts/industrial/expansion_quota_retry_20261116.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def test_no_request_before_reset_even_with_explicit_retry(monkeypatch):
    monkeypatch.setattr(m,'check',lambda:{'not_before_unix':100})
    monkeypatch.setattr(m.time,'time',lambda:99)
    def forbidden(*a,**k):pytest.fail('teacher must not execute before reset')
    monkeypatch.setattr(m.campaign.pilot,'execute',forbidden)
    with pytest.raises(AssertionError,match='quota reset'):m.execute()

def test_followup_cannot_be_replayed_after_start(monkeypatch,tmp_path):
    import json
    monkeypatch.setattr(m,'OUT',tmp_path)
    monkeypatch.setattr(m.quota,'verify_sources',lambda:None)
    monkeypatch.setattr(m.original.authorization,'require_grant',lambda *a: {})
    (tmp_path/'manifest.json').write_text(json.dumps({'files':{},'actual_user_reply':m.REPLY,'task_id':'diversity_train_27'}))
    (tmp_path/'started.json').write_text('{}')
    with pytest.raises(AssertionError,match='already attempted'):m.check()
