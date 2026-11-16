import hashlib
import json
from pathlib import Path

import pytest

from industrial_agent.training import experiment_4b_formal as gate


def test_4b_formal_pointer_absence_never_creates_acceptance(tmp_path):
    pointer = tmp_path / 'missing.json'
    with pytest.raises(ValueError, match='pointer missing'):
        gate.require_formal_4b(pointer)
    assert not pointer.exists()


def test_4b_formal_rejects_changed_or_unaccepted_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, 'ROOT', tmp_path)
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'status': 'candidate_not_accepted', 'base_model': 'Qwen/Qwen3-4B', 'active_routes': ['verl']}))
    pointer = tmp_path / 'pointer.json'
    pointer.write_text(json.dumps({'manifest': 'manifest.json', 'sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}))
    with pytest.raises(ValueError, match='not accepted'):
        gate.require_formal_4b(pointer)
    manifest.write_text('{}')
    with pytest.raises(ValueError, match='manifest changed'):
        gate.require_formal_4b(pointer)


def test_4b_formal_requires_bound_data_evidence_and_config(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, 'ROOT', tmp_path)
    model = tmp_path / 'model'; model.mkdir()
    monkeypatch.setattr(gate, 'MODEL_PATH', model)
    def put(name, value):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    data = put('train.jsonl', '{"synthetic_test":true}\n')
    data_hash = digest(data)
    card = put('card.json', json.dumps({'status': 'accepted_for_sft', 'data_sha256': data_hash}))
    profile = put('profile.json', '{}')
    config = put('configs/industrial/test.yaml', 'model:\n  path: ' + str(model) + '\n  external_lib: industrial_agent.training.test_integration\n  enable_gradient_checkpointing: true\n  lora_rank: 8\nengine:\n  ulysses_sequence_parallel_size: 2\n  dtype: bfloat16\ndata:\n  truncation: error\noptim:\n  optimizer_impl: industrial_agent.training.test_optimizer\n  optimizer: FP32MasterAdamW\n')
    integration = put('src/industrial_agent/training/test_integration.py', '# test')
    optimizer = put('src/industrial_agent/training/test_optimizer.py', '# test')
    frozen = [data, card, profile, config, integration, optimizer]
    for name in ('scripts/industrial/run_verl_4b_formal.py', 'scripts/industrial/verl_4b_formal_entry.py',
                 'src/industrial_agent/training/experiment_4b_formal.py', 'src/industrial_agent/training/verl_data.py'):
        frozen.append(put(name, '# test'))
    for name in ('config.json', 'tokenizer.json', 'tokenizer_config.json', 'model.safetensors.index.json',
                 'model-00001-of-00003.safetensors', 'model-00002-of-00003.safetensors', 'model-00003-of-00003.safetensors'):
        frozen.append(put('model/' + name, 'synthetic'))
    evidence = {}
    for key in gate.REQUIRED:
        path = put('evidence/' + key, 'synthetic evidence')
        evidence[key] = {'passed': True, 'path': str(path.relative_to(tmp_path)), 'sha256': digest(path)}
    proof = put('acceptance.json', json.dumps({'status': 'accepted', 'experiment_id': 'test', 'data_sha256': data_hash,
                                               'context': 49152, 'stability_updates': 20, 'evidence': evidence}))
    frozen.append(proof)
    frozen_files = {(str(x) if x.parent == model else str(x.relative_to(tmp_path))): digest(x) for x in frozen}
    experiment = {'status': 'accepted_for_formal_sft', 'base_model': 'Qwen/Qwen3-4B',
                  'model_revision': '3101254bbe4169895668a0e7653c3fd1f313576e', 'active_routes': ['verl'],
                  'experiment_id': 'test', 'training_data': 'train.jsonl', 'data_card': 'card.json',
                  'data_sha256': data_hash, 'acceptance': 'acceptance.json', 'context': 49152,
                  'context_profile': 'profile.json', 'integration_source': 'src/industrial_agent/training/test_integration.py',
                  'optimizer_source': 'src/industrial_agent/training/test_optimizer.py',
                  'sft_config': 'test', 'frozen_files': frozen_files}
    manifest = put('manifest.json', json.dumps(experiment))
    pointer = put('pointer.json', json.dumps({'manifest': 'manifest.json', 'sha256': digest(manifest)}))
    assert gate.require_formal_4b(pointer)['experiment_id'] == 'test'
    (tmp_path / evidence['49k_continuous_resume']['path']).write_text('changed')
    with pytest.raises(ValueError, match='49k_continuous_resume'):
        gate.require_formal_4b(pointer)
