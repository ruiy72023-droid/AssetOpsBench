import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/industrial/freeze_expansion_data_20261116.py'
spec = importlib.util.spec_from_file_location('freeze_expansion_test', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def row(count, *, evidence='unchanged', transcript=None):
    state = {'state_version': count, 'budget': {'calls': count}, 'messages': transcript or [],
             'evidence': evidence, 'verification_query_counts': {'op': count}, 'verification_query_limit': 8}
    return {'episode_id': 'episode', 'messages': [{'role': 'user', 'content': json.dumps(state)}],
            'completion': json.dumps({'action': 'verify_operation', 'operation_id': 'op', 'state_version': count})}


def test_never_freeze_before_all_actual_batch_closures(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'OUT', tmp_path / 'final')
    monkeypatch.setattr(module.campaign, 'OUT', tmp_path / 'campaign')
    monkeypatch.setattr(module.campaign, 'check', lambda: {'cases': [{}] * 35})
    with pytest.raises(ValueError, match='All seven'):
        module.freeze()
    assert not (tmp_path / 'final').exists()


def test_query_recurrence_preserves_full_rows_without_frequency_adjudication():
    blocks = module.repeated_verification_blocks([row(3), row(4), row(5), row(6)])
    assert blocks[0]['rows_1based'] == [1, 2, 3, 4]
    assert blocks[0]['decision'] == 'retain_all_new_rows_without_an_additional_frequency_decision'


def test_changed_evidence_or_transcript_is_not_equivalent_repetition():
    assert not module.repeated_verification_blocks([row(3), row(4, evidence='receipt arrived')])
    assert not module.repeated_verification_blocks([row(3), row(4, transcript=['new approval'])])
