"""Admission cannot hide missing judgments or salvage disputed fragments."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/industrial/expansion_batch_review_20261116.py'
spec = importlib.util.spec_from_file_location('expansion_review_test', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def plan():
    return {'rows': 3, 'episodes': [
        {'task_id': 'a', 'episode_id': 'a', 'rows_0based': [0, 1]},
        {'task_id': 'b', 'episode_id': 'b', 'rows_0based': [2]}]}


def result(rows):
    return {'error': None, 'transport_and_format_passed': True,
            'calibration_passed': True, 'settlement_halt': None,
            'judgment': {'rows': [{'row': i, 'verdict': v, 'reason': 'visible evidence',
                                  'evidence_refs': ['state']} for i, v in rows]}}


def test_uncertainty_holds_whole_episode_preserving_disagreement():
    decisions = module.episode_decisions(plan(), [result([(0, 'acceptable'), (1, 'uncertain'), (2, 'acceptable')])])
    assert not decisions[0]['eligible_for_final_archive']
    assert decisions[0]['rows_0based'] == [0, 1]
    assert decisions[0]['disputed_rows_retained'][0]['row'] == 1
    assert decisions[1]['eligible_for_final_archive']


def test_missing_actual_judgment_cannot_close_batch():
    with pytest.raises(ValueError, match='exact candidate rows'):
        module.episode_decisions(plan(), [result([(0, 'acceptable'), (2, 'acceptable')])])


def test_duplicate_judgment_cannot_replace_missing_row():
    with pytest.raises(ValueError, match='Duplicate'):
        module.episode_decisions(plan(), [result([(0, 'acceptable'), (0, 'acceptable'), (2, 'acceptable')])])


def test_failed_calibration_invalidates_review():
    response = result([(0, 'acceptable'), (1, 'acceptable'), (2, 'acceptable')])
    response['calibration_passed'] = False
    with pytest.raises(ValueError, match='calibration'):
        module.episode_decisions(plan(), [response])
