import json
from pathlib import Path
import pytest
from industrial_agent import judge_sampling as sampling
from industrial_agent.spending import SpendingBlocked
from tests.industrial.test_judge_stages import configured,transport,approved
from industrial_agent import contract_probe as probe


def test_sampling_requires_three_representative_reviews(tmp_path,monkeypatch):
    configured(tmp_path,monkeypatch)
    with pytest.raises(SpendingBlocked,match='representative'):sampling.build_plan(0)


def test_oversize_samples_cannot_be_prepared_after_calibration(tmp_path,monkeypatch):
    configured(tmp_path,monkeypatch)
    monkeypatch.setattr(sampling,'stage_proof',lambda *args:{'synthetic':True})
    jobs=json.loads((sampling.ROOT/'artifacts/industrial/deepseek_calibration_20261108/sample_jobs.json').read_text())
    for index,job in enumerate(jobs):
        if job['status']!='eligible':
            with pytest.raises(SpendingBlocked,match='isolated'):sampling.build_plan(index)


def test_exact_saved_judgment_is_reused_without_new_call(tmp_path,monkeypatch):
    configured(tmp_path,monkeypatch)
    monkeypatch.setattr(sampling,'stage_proof',lambda *args:{'synthetic':True})
    monkeypatch.setattr(sampling,'already_reviewed',lambda *args:{'synthetic_saved_body':True})
    with pytest.raises(SpendingBlocked,match='reuse exact'):sampling.build_plan(0)


def test_known_incomplete_exact_sample_cannot_be_prepared_again(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch)
    cfg['max_output_tokens']=8192
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    monkeypatch.setattr(sampling,'stage_proof',lambda *args:{'synthetic':True})
    plan=sampling.build_plan(4);case=plan['cases'][0]
    cfg['generation_calibration_findings']={'judge':{'model':case['body']['model'],'failed_body_sha256':case['body_sha256']}}
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(SpendingBlocked,match='known incomplete'):sampling.build_plan(4)
