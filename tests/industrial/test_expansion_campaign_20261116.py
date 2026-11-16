import importlib.util
import json
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location('expansion_campaign', Path(__file__).resolve().parents[2] / 'scripts/industrial/run_expansion_campaign_20261116.py')
campaign = importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, 'OUT', tmp_path)
    policy = tmp_path / 'policy.json'
    policy.write_text('{}')
    monkeypatch.setattr(campaign, 'POLICY', policy)
    monkeypatch.setattr(campaign, 'verify_policy', lambda *args: {})
    manifest = {'files': {str(policy): campaign.sha(policy)}, 'cases': []}
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    return manifest


def test_selection_excludes_failed_and_quarantined_conditions():
    selected = [tid for batch in campaign.PRIORITY for tid in batch]
    assert len(selected) == len(set(selected)) == 35
    assert not set(selected) & {'diversity_train_04', 'diversity_train_10', 'diversity_train_24', 'short_train_30', 'short_train_28'}


def test_scope_hash_drift_blocks_before_execution(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    campaign.POLICY.write_text('{"changed":true}')
    with pytest.raises(AssertionError, match='Frozen file changed'):
        campaign.check()


@pytest.mark.parametrize('marker', ['OPERATION_CLOSED.json', 'STOP_REQUESTED.json'])
def test_closed_or_stopped_campaign_cannot_execute(tmp_path, monkeypatch, marker):
    setup(tmp_path, monkeypatch)
    (tmp_path / marker).write_text('{}')
    with pytest.raises(AssertionError):
        campaign.check()


def test_offline_failure_blocks_before_request(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / 'offline_readiness.json').write_text('{"passed":false}')
    with pytest.raises(AssertionError, match='Offline checks'):
        campaign.execute(1)


def test_batch_cannot_be_replayed(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / 'offline_readiness.json').write_text('{"passed":true}')
    directory = tmp_path / 'batch_01'
    directory.mkdir()
    (directory / 'execution_started.json').write_text('{}')
    with pytest.raises(AssertionError, match='already attempted'):
        campaign.execute(1)


def test_next_batch_requires_source_review_and_coverage(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / 'offline_readiness.json').write_text('{"passed":true}')
    (tmp_path / 'batch_02').mkdir()
    with pytest.raises(AssertionError, match='coverage decision required'):
        campaign.execute(2)
