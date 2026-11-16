import json
import pytest
from industrial_agent.training import experiment as ex


def make(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, 'ROOT', tmp_path)
    source = tmp_path/'source.py'
    source.write_text('frozen source')
    manifest = {'active_routes':['verl'],'base_model':'Qwen3-1.7B','experiment_id':'test',
                'data_sha256':'data','stage_acceptance':{'sft':'acceptance.json'},
                'frozen_files':{'source.py':ex.sha(source)}}
    file = tmp_path/'experiment.json'
    file.write_text(json.dumps(manifest))
    pointer = tmp_path/'active.json'
    pointer.write_text(json.dumps({'manifest':'experiment.json','sha256':ex.sha(file)}))
    return pointer, source


def test_changed_code_rejects_before_missing_acceptance(tmp_path, monkeypatch):
    pointer, source = make(tmp_path, monkeypatch)
    source.write_text('changed')
    with pytest.raises(ValueError, match='frozen experiment file changed'):
        ex.require_stage('sft', path=pointer)


def test_missing_empirical_proof_cannot_be_plan(tmp_path, monkeypatch):
    pointer, _ = make(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='missing empirical'):
        ex.require_stage('sft', path=pointer)
    with pytest.raises(ValueError, match='inactive'):
        ex.require_stage('sft', route='custom', path=pointer)


def test_empty_accepted_document_cannot_bypass_evidence(tmp_path, monkeypatch):
    pointer, _ = make(tmp_path, monkeypatch)
    (tmp_path/'acceptance.json').write_text(json.dumps({'status':'accepted','experiment_id':'test','data_sha256':'data'}))
    with pytest.raises(ValueError, match='capacity_resume'):
        ex.require_stage('sft', path=pointer)
