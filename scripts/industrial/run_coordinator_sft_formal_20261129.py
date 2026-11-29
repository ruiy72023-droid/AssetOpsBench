"""Freeze, launch and select one 8B coordinator checkpoint on the approved native data."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

from freeze_coordinator_sft_targets_20261129 import targets
from prepare_system_correction_sft_20261129 import verify_files
from prepare_system_sft_20261120 import MODEL, ROOT
from run_coordinator_sft_preflight_20261129 import COMMIT, UPSTREAM
from run_system_reviews_20261120 import read, sha, write


NATIVE = 'industrial_agent.training.verl_coordinator_native'
FORMAL = 'industrial_agent.training.verl_coordinator_formal'
EPOCHS = 2
SEED = 73


def offline_coverage(data, card):
    from industrial_agent.training.verl_coordinator_formal import batch_signature, dataset_signatures, loader, weighted_validation
    from industrial_agent.training.verl_coordinator_native import NativeDecisionDataset
    from omegaconf import OmegaConf
    from transformers import AutoTokenizer

    replay = read(Path(card['source_replay']) / 'replay_card.json')
    groups = {e['episode_id']: read(Path(e['case']) / 'plan.json')['private']['group'] for e in replay['episodes']}
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    config = OmegaConf.create({'max_length': 16384, 'truncation': 'error', 'pad_mode': 'no_padding'})
    paths = {s: data / (s + '.tokens.jsonl') for s in ('train', 'validation')}
    sets = {s: NativeDecisionDataset(str(p), tokenizer, config) for s, p in paths.items()}
    expected = {s: dataset_signatures(d) for s, d in sets.items()}
    if any(len(sets[s]) != card['rows_by_split'][s] or len(set(expected[s])) != len(sets[s]) for s in sets):
        raise ValueError('all source token rows need unique identities and complete coverage')
    if set(expected['train']) & set(expected['validation']):
        raise ValueError('validation and training identities overlap')
    train_sampler, train_loader = loader(sets['train'], pad_mode=config.pad_mode, shuffle=True, seed=SEED)
    training_order = []
    for epoch in range(EPOCHS):
        train_sampler.set_epoch(epoch)
        rows = [batch_signature(batch) for batch in train_loader]
        if Counter(rows) != Counter(expected['train']):
            raise ValueError('formal loader omitted or duplicated a training decision')
        training_order.append(rows)

    _, val_loader = loader(sets['validation'], pad_mode=config.pad_mode, shuffle=False, seed=SEED)
    validation_order = []
    for batch, row in zip(val_loader, targets(paths['validation']), strict=True):
        total = int(batch['loss_mask'].values().sum())
        if total != row['supervised_tokens']:
            raise ValueError('collated effective target count differs from the frozen validation row')
        validation_order.append({'batch_sha256': batch_signature(batch), 'supervised_tokens': total,
            'episode_id': row['episode_id'], 'audit_call_id': row['audit_call_id'], 'mechanism': groups[row['episode_id']]})
    if [r['batch_sha256'] for r in validation_order] != expected['validation']:
        raise ValueError('formal loader omitted, duplicated or reordered validation decisions')
    n = sum(r['supervised_tokens'] for r in validation_order)
    # Use unequal fixture losses at the exact dataset weights to distinguish token weighting from row weighting.
    fixture = [{**r, 'loss': float(i + 1)} for i, r in enumerate(validation_order)]
    estimate = weighted_validation(fixture)
    independent = math.fsum(r['loss'] for r in fixture for _ in range(r['supervised_tokens'])) / n
    official_mean = math.fsum(r['loss'] * r['supervised_tokens'] * len(fixture) / n for r in fixture) / len(fixture)
    if (n != card['supervised_tokens_by_split']['validation'] or estimate != independent
            or not math.isclose(estimate, official_mean, abs_tol=1e-14)
            or math.isclose(estimate, sum(r['loss'] for r in fixture) / len(fixture))):
        raise ValueError('weighted validation differs from explicit per-token reference')
    return expected['train'], training_order, validation_order


def freeze(data, preflight, output, reply_file):
    data, preflight, output = (p.resolve() for p in (data, preflight, output))
    reply = reply_file.read_text().strip()
    if output.exists() or output.parent != data.parent or not reply:
        raise ValueError('fresh formal output beside the accepted view and actual user instruction required')
    card_path = data / 'token_data_card.json'
    card = read(card_path)
    preflight_plan = read(preflight / 'plan.json')
    evidence = read(preflight / 'verification.json')
    if (card['status'] != 'accepted_native_token_data' or card['optimizer_role'] != 'coordinator'
            or card['rows_by_split'] != {'train': 97, 'validation': 65} or not evidence['passed']
            or evidence['plan_sha256'] != sha(preflight / 'plan.json') or preflight_plan['dataset'] != str(data)
            or preflight_plan['numerical_environment'].get('FLASH_ATTENTION_DETERMINISTIC') != '1'):
        raise ValueError('exact corrected dataset and successful deterministic 8B proof required')
    verify_files(preflight_plan['sources_sha256'])
    verify_files({str(preflight / name): digest for name, digest in evidence['run_files_sha256'].items()})
    verify_files({str(data / name): digest for name, digest in card['token_files_sha256'].items()})
    verify_files(card['tokenizer_files_sha256'])
    if subprocess.check_output(['git', '-C', str(UPSTREAM), 'rev-parse', 'HEAD'], text=True).strip() != COMMIT:
        raise ValueError('VeRL checkout differs from the tested runtime')
    signatures, training_order, validation_order = offline_coverage(data, card)
    scratch = Path(mkdtemp(prefix='assetops-coordinator-formal-'))
    steps = len(signatures)
    base_command = read(preflight / 'continuous.command.json')
    overrides = {'data.train_files': str(data / 'train.tokens.jsonl'),
                 'data.val_files': str(data / 'validation.tokens.jsonl'),
                 'trainer.total_epochs': str(EPOCHS), 'trainer.total_training_steps': str(EPOCHS * steps),
                 'trainer.save_freq': 'after_each_epoch', 'trainer.test_freq': 'after_each_epoch',
                 'trainer.default_local_dir': str(scratch / 'checkpoints')}
    command = [FORMAL if item == NATIVE else (item.partition('=')[0] + '=' + overrides[item.partition('=')[0]])
               if item.partition('=')[0] in overrides else item for item in base_command]
    files = {**preflight_plan['sources_sha256'], **card['tokenizer_files_sha256'],
             **{str(data / name): digest for name, digest in card['token_files_sha256'].items()}}
    for path in (preflight / 'verification.json', preflight / 'plan.json', preflight / 'continuous.command.json',
                 Path(__file__), ROOT / 'src/industrial_agent/training/verl_coordinator_formal.py'):
        files[str(path)] = sha(path)
    proposal = {'formal_sft_authorized': True, 'actual_user_instruction': reply, 'scope': 'local coordinator-only LoRA SFT',
        'dataset': str(data), 'data_card_sha256': sha(card_path), 'source_sha256': files, 'seed': SEED,
        'base_model': str(MODEL), 'base_download_manifest_sha256': preflight_plan['base_download_manifest_sha256'],
        'engine_commit': COMMIT, 'numerical_environment': preflight_plan['numerical_environment'], 'command': command,
        'train_dataset_signatures': signatures, 'training_order': training_order, 'validation_order': validation_order,
        'training_supervised_tokens': card['supervised_tokens_by_split']['train'],
        'validation_supervised_tokens': card['supervised_tokens_by_split']['validation'],
        'steps_per_epoch': steps, 'total_updates': steps * EPOCHS, 'checkpoint_steps': [steps, steps * EPOCHS],
        'validation_steps': [0, steps, steps * EPOCHS], 'local_checkpoint_directory': str(scratch / 'checkpoints'),
        'selection_rule': 'minimum effective-target-token mean validation NLL among the two trained checkpoints, exact ties choose earlier',
        'dev_base': card['dev_baseline'], 'offline_loader_and_validation_aggregation_verified': True}
    output.mkdir()
    write(output / 'manifest.json', proposal)
    return {k: proposal[k] for k in ('steps_per_epoch', 'total_updates', 'checkpoint_steps', 'validation_steps',
                                    'training_supervised_tokens', 'validation_supervised_tokens', 'local_checkpoint_directory')}


def export_adapter(checkpoint, output):
    import torch
    from peft import LoraConfig, TaskType
    from safetensors.torch import save_file
    from torch.distributed.tensor import Shard
    from local_8b_identity import REVISION

    states = [torch.load(checkpoint / f'model_world_size_2_rank_{rank}.pt', map_location='cpu',
                         mmap=True, weights_only=False) for rank in range(2)]
    layers = read(MODEL / 'config.json')['num_hidden_layers']
    keys = {f'base_model.model.model.layers.{i}.self_attn.{module}.lora_{matrix}.default.weight'
            for i in range(layers) for module in ('q_proj', 'v_proj') for matrix in ('A', 'B')}
    if any({k for k in state if '.lora_' in k} != keys for state in states):
        raise ValueError('checkpoint adapter parameter keys differ from the frozen LoRA targets')
    adapter = {}
    for key in sorted(keys):
        left, right = (s[key] for s in states)
        if (len(left.placements) != 1 or not isinstance(left.placements[0], Shard)
                or left.placements != right.placements or left.shape != right.shape
                or left.dtype != right.dtype or left.dtype != torch.bfloat16):
            raise ValueError('unexpected adapter sharding or precision')
        value = torch.cat([left.to_local(), right.to_local()], dim=left.placements[0].dim).contiguous()
        if value.shape != left.shape or not torch.isfinite(value).all():
            raise ValueError('adapter shard export failed shape or finite-value check')
        adapter[key.replace('.default.weight', '.weight')] = value
    output.mkdir()
    config = LoraConfig(base_model_name_or_path=str(MODEL), revision=REVISION, r=8, lora_alpha=16,
                        target_modules=['q_proj', 'v_proj'], lora_dropout=0, bias='none',
                        task_type=TaskType.CAUSAL_LM, inference_mode=True)
    config.save_pretrained(output)
    save_file(adapter, output / 'adapter_model.safetensors', metadata={'format': 'pt'})
    return {name: sha(output / name) for name in ('adapter_config.json', 'adapter_model.safetensors')}


def select(output, manifest):
    from industrial_agent.training.verl_coordinator_formal import weighted_validation
    expected = manifest['validation_order']
    metrics = {}
    for step in manifest['validation_steps']:
        report = read(output / f'validation_{step}.json')
        rows = report['decisions_detail']
        metadata = [{k: r[k] for k in e} for r, e in zip(rows, expected, strict=True)]
        if (metadata != expected or report['step'] != step or weighted_validation(rows) != report['mean_token_nll']
                or not math.isfinite(report['mean_token_nll'])):
            raise ValueError('selection requires exact held-out validation and token-weighted scores')
        metrics[step] = report['mean_token_nll']
    checkpoint_root = Path(manifest['local_checkpoint_directory'])
    for step in manifest['checkpoint_steps']:
        report = read(output / f'checkpoint_{step}.json')
        if report['train_rows'] != manifest['steps_per_epoch'] or report['step'] != step:
            raise ValueError('selection requires one completed training epoch per checkpoint')
    step = min(manifest['checkpoint_steps'], key=lambda i: (metrics[i], i))
    with TemporaryDirectory(dir=output) as temporary:
        staged = Path(temporary) / 'selected_adapter'
        hashes = export_adapter(checkpoint_root / f'global_step_{step}', staged)
        staged.rename(output / 'selected_adapter')
    result = {'status': 'checkpoint_selected', 'selected_step': step, 'validation_mean_token_nll': metrics,
              'adapter_sha256': hashes, 'manifest_sha256': sha(output / 'manifest.json'),
              'raw_base_dev_path': manifest['dev_base']}
    write(output / 'selection.json', result)
    return result


def run(output):
    manifest = read(output / 'manifest.json')
    if not manifest['formal_sft_authorized'] or (output / 'started.json').exists():
        raise ValueError('formal launch must be new and authorized')
    verify_files(manifest['source_sha256'])
    digest = sha(output / 'manifest.json')
    write(output / 'started.json', {'manifest_sha256': digest, 'pid': os.getpid()})
    env = {**os.environ, **manifest['numerical_environment'], 'AOB_FORMAL_SFT_DIR': str(output),
           'AOB_FORMAL_SFT_MANIFEST_SHA256': digest, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
           'WANDB_MODE': 'disabled', 'OMP_NUM_THREADS': '2', 'MKL_NUM_THREADS': '2',
           'TOKENIZERS_PARALLELISM': 'false', 'UCX_VFS_ENABLE': 'n', 'HYDRA_FULL_ERROR': '1',
           'CUDA_VISIBLE_DEVICES': '0,1'}
    try:
        with (output / 'training.log').open('x') as logfile:
            subprocess.run(manifest['command'], cwd=Path(manifest['local_checkpoint_directory']).parent,
                           stdout=logfile, stderr=subprocess.STDOUT, env=env, check=True)
        result = select(output, manifest)
    except Exception as error:
        write(output / 'formal_result.json', {'status': 'stopped', 'error': type(error).__name__, 'message': str(error)})
        raise
    write(output / 'formal_result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    prepare_parser = commands.add_parser('freeze')
    for name in ('data', 'preflight', 'output', 'reply_file'):
        prepare_parser.add_argument(name, type=Path)
    commands.add_parser('run').add_argument('output', type=Path)
    args = parser.parse_args()
    result = (freeze(args.data, args.preflight, args.output, args.reply_file) if args.mode == 'freeze'
              else run(args.output.resolve()))
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
