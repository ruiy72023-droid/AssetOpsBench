"""Verify the one validation-selected Qwen3-8B policy before its dev use."""
from hashlib import sha256
import json
import math
from pathlib import Path

from local_8b_identity import MODEL, REVISION, sha


def selected_policy(directory):
    directory = Path(directory).resolve()
    selection_path, manifest_path = (directory / name for name in ('selection.json', 'manifest.json'))
    manifest = json.loads(manifest_path.read_text())
    selection = json.loads(selection_path.read_text())
    metrics = {int(k): v for k, v in selection['validation_mean_token_nll'].items()}
    steps = manifest['checkpoint_steps']
    if (selection['status'] != 'checkpoint_selected' or selection['manifest_sha256'] != sha(manifest_path)
            or manifest.get('formal_sft_authorized') is not True or manifest['base_model'] != str(MODEL)
            or steps != [97, 194] or set(metrics) != {0, *steps} or not all(math.isfinite(v) for v in metrics.values())
            or selection['selected_step'] != min(steps, key=lambda i: (metrics[i], i))):
        raise ValueError('selected coordinator must bind the predeclared validation rule and complete formal run')
    adapter = directory / 'selected_adapter'
    files = {name: sha(adapter / name) for name in ('adapter_config.json', 'adapter_model.safetensors')}
    if files != selection['adapter_sha256']:
        raise ValueError('selected coordinator adapter contents changed')
    cfg = json.loads((adapter / 'adapter_config.json').read_text())
    if (cfg['base_model_name_or_path'] != str(MODEL) or cfg['revision'] != REVISION or cfg['r'] != 8
            or cfg['lora_alpha'] != 16 or set(cfg['target_modules']) != {'q_proj', 'v_proj'}
            or cfg['lora_dropout'] != 0 or cfg['bias'] != 'none'):
        raise ValueError('selected adapter does not match the frozen target modules and base revision')
    identity = sha256(json.dumps({'base_revision': REVISION, 'adapter_files': files}, sort_keys=True).encode()).hexdigest()
    return {'model': 'Qwen3-8B:sft-' + identity[:12], 'policy_version': identity, 'revision': REVISION,
            'adapter_path': str(adapter), 'adapter_files_sha256': files, 'formal_directory': str(directory),
            'selection_sha256': sha(selection_path), 'selected_step': selection['selected_step']}
