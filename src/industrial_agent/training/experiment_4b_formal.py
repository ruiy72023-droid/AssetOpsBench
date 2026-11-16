"""Fail-closed identity and evidence checks for a future 4B formal run."""
import hashlib
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[3]
POINTER = ROOT / 'configs/industrial/verl_4b_formal_experiment.json'
MODEL_PATH = Path('/opt/data/private/industrial-models/Qwen3-4B')
REQUIRED = ('data_semantics_and_coverage', 'official_mask_and_no_truncation',
            '49k_continuous_resume', 'optimizer_stability', 'distributed_loss_gradient_parity', 'full_reserved_output',
            'whole_task_budget', 'current_protocol_base_dev')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def require_formal_4b(pointer=POINTER):
    if not Path(pointer).is_file():
        raise ValueError('formal 4B blocked: accepted experiment pointer missing')
    ref = json.loads(Path(pointer).read_text())
    path = ROOT / ref['manifest']
    if sha(path) != ref['sha256']:
        raise ValueError('formal 4B blocked: experiment manifest changed')
    experiment = json.loads(path.read_text())
    if (experiment.get('status') != 'accepted_for_formal_sft'
            or experiment.get('base_model') != 'Qwen/Qwen3-4B'
            or experiment.get('model_revision') != '3101254bbe4169895668a0e7653c3fd1f313576e'
            or experiment.get('active_routes') != ['verl']):
        raise ValueError('formal 4B blocked: experiment is not accepted')
    expected_model = MODEL_PATH
    required_files = {experiment['training_data'], experiment['data_card'], experiment['acceptance'],
                      experiment['context_profile'], experiment['integration_source'], experiment['optimizer_source'],
                      'configs/industrial/' + experiment['sft_config'] + '.yaml',
                      'scripts/industrial/run_verl_4b_formal.py',
                      'scripts/industrial/verl_4b_formal_entry.py',
                      'src/industrial_agent/training/experiment_4b_formal.py',
                      'src/industrial_agent/training/verl_data.py'}
    required_files |= {str(expected_model / f'model-{i:05d}-of-00003.safetensors') for i in (1, 2, 3)}
    required_files |= {str(expected_model / name) for name in ('config.json', 'tokenizer.json', 'tokenizer_config.json', 'model.safetensors.index.json')}
    if not required_files.issubset(experiment['frozen_files']):
        raise ValueError('formal 4B blocked: incomplete frozen file set')
    for name, expected in experiment['frozen_files'].items():
        if sha(ROOT / name) != expected:
            raise ValueError('formal 4B blocked: frozen file changed: ' + name)
    config = yaml.safe_load((ROOT / 'configs/industrial' / (experiment['sft_config'] + '.yaml')).read_text())
    integration = Path(experiment['integration_source'])
    if not str(integration).startswith('src/') or integration.suffix != '.py' or '..' in integration.parts:
        raise ValueError('formal 4B blocked: invalid integration source')
    expected_module = '.'.join(integration.with_suffix('').parts[1:])
    optimizer = Path(experiment['optimizer_source'])
    if not str(optimizer).startswith('src/') or optimizer.suffix != '.py' or '..' in optimizer.parts:
        raise ValueError('formal 4B blocked: invalid optimizer source')
    optimizer_module = '.'.join(optimizer.with_suffix('').parts[1:])
    if (config['model'].get('path') != str(expected_model)
            or config['model'].get('external_lib') != expected_module
            or config['optim'].get('optimizer_impl') != optimizer_module
            or config['optim'].get('optimizer') != 'FP32MasterAdamW'
            or config['model'].get('enable_gradient_checkpointing') is not True
            or not isinstance(config['model'].get('lora_rank'), int) or config['model']['lora_rank'] <= 0
            or config['engine'].get('ulysses_sequence_parallel_size') != 2
            or config['engine'].get('dtype') != 'bfloat16'
            or config['data'].get('truncation') != 'error'):
        raise ValueError('formal 4B blocked: config does not match validated BF16 LoRA/SP2 profile')
    card_path = ROOT / experiment['data_card']
    card = json.loads(card_path.read_text())
    data = ROOT / experiment['training_data']
    digest = sha(data)
    if card.get('status') != 'accepted_for_sft' or card.get('data_sha256') != digest or experiment.get('data_sha256') != digest:
        raise ValueError('formal 4B blocked: data card or exact data not accepted')
    proof_path = ROOT / experiment['acceptance']
    proof = json.loads(proof_path.read_text())
    if (proof.get('status') != 'accepted' or proof.get('experiment_id') != experiment['experiment_id']
            or proof.get('data_sha256') != digest or proof.get('context') != experiment['context']):
        raise ValueError('formal 4B blocked: acceptance identity mismatch')
    for name in REQUIRED:
        item = proof.get('evidence', {}).get(name, {})
        evidence = ROOT / item.get('path', '__missing__')
        if item.get('passed') is not True or not evidence.is_file() or sha(evidence) != item.get('sha256'):
            raise ValueError('formal 4B blocked: missing evidence ' + name)
    if proof.get('stability_updates', 0) < 20:
        raise ValueError('formal 4B blocked: long-run stability evidence missing')
    return experiment
