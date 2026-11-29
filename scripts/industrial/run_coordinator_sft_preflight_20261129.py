"""Run the bounded two-GPU VeRL coordinator SFT update and restart preflight."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import os
import subprocess
import sys
from tempfile import mkdtemp

from freeze_coordinator_sft_targets_20261129 import targets
from prepare_system_correction_sft_20261129 import verify_files, write_jsonl
from prepare_system_sft_20261120 import MODEL, ROOT
from run_system_reviews_20261120 import read, sha, write


MODULE = 'industrial_agent.training.verl_coordinator_native'
UPSTREAM = Path('/opt/industrial-upstream/verl-v0.6.1')
COMMIT = 'd62da4950573d7a4b7ef2362337952e7ab59e78d'


def prepare(data, output):
    from industrial_agent.training.verl_coordinator_native import NativeDecisionDataset
    from omegaconf import OmegaConf
    from transformers import AutoTokenizer

    data, output = data.resolve(), output.resolve()
    card_path = data / 'token_data_card.json'
    card = read(card_path)
    if (output.exists() or output.parent != data.parent or card['formal_training_activated']
            or card['optimizer_role'] != 'coordinator' or card['status'] != 'accepted_native_token_data'):
        raise ValueError('preflight requires a fresh output and an accepted coordinator-only view')
    verify_files({str(data / name): digest for name, digest in card['token_files_sha256'].items()})
    verify_files(card['tokenizer_files_sha256'])
    if subprocess.check_output(['git', '-C', str(UPSTREAM), 'rev-parse', 'HEAD'], text=True).strip() != COMMIT:
        raise ValueError('native VeRL upstream commit differs from the pinned checkout')
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    config = OmegaConf.create({'max_length': 16384, 'truncation': 'error', 'pad_mode': 'no_padding'})
    picked, counts = {}, {}
    for split, count in (('train', 2), ('validation', 1)):
        path = data / (split + '.tokens.jsonl')
        dataset = NativeDecisionDataset(str(path), tokenizer, config)
        rows = targets(path)
        if len(dataset) != card['rows_by_split'][split] or any(r['split'] != split for r in rows):
            raise ValueError('wrong split in native loader acceptance')
        picked[split] = sorted(rows, key=lambda r: len(r['input_ids']), reverse=True)[:count]
        counts[split] = len(dataset)

    output.mkdir()
    scratch = Path(mkdtemp(prefix='assetops-qwen3-8b-sft-'))
    paths, samples = {}, {}
    for split, rows in picked.items():
        path = output / (split + '.probe.jsonl')
        write_jsonl(path, rows)
        paths[split] = path
        samples[split] = [{**{k: r[k] for k in ('episode_id', 'audit_call_id', 'supervised_tokens')},
                           'tokens': len(r['input_ids'])} for r in rows]
    files = {str(p): sha(p) for p in (card_path, Path(__file__), *paths.values(),
             ROOT / 'src/industrial_agent/training/verl_coordinator_native.py',
             ROOT / 'src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py',
             ROOT / 'src/industrial_agent/training/verl_4b_sp_candidate.py',
             ROOT / 'src/industrial_agent/training/verl_sft_compat.py',
             ROOT / 'src/industrial_agent/training/fp32_master_adamw_candidate.py')}
    model_manifest = MODEL / 'download_manifest.json'
    plan = {'dataset': str(data), 'native_rows_checked_by_split': counts, 'probe_rows': samples,
            'sources_sha256': files, 'base_model': str(MODEL), 'base_download_manifest_sha256': sha(model_manifest),
            'local_checkpoints': str(scratch), 'verL_upstream': COMMIT, 'seed': 73, 'total_updates': 2,
            'max_length': 16384, 'loss_atol': 1e-5, 'adapter_atol': 1e-6, 'optimizer_atol': 1e-6,
            'numerical_environment': {'FLASH_ATTENTION_DETERMINISTIC': '1', 'CUBLAS_WORKSPACE_CONFIG': ':4096:8'},
            'optimizer': 'FP32MasterAdamW', 'lora_rank': 8, 'lora_target_modules': ['q_proj', 'v_proj'],
            'strategy': 'fsdp2', 'ulysses_sequence_parallel_size': 2, 'formal_training_activated': False}
    write(output / 'plan.json', plan)
    return plan


def run(output, plan, branch):
    scratch = Path(plan['local_checkpoints'])
    destination = scratch / branch
    command = [sys.executable, '-m', 'torch.distributed.run', '--standalone', '--nproc-per-node=2',
               '--module', MODULE,
               f'data.train_files={output / "train.probe.jsonl"}', f'data.val_files={output / "validation.probe.jsonl"}',
               f'data.custom_cls.path=pkg://{MODULE}', 'data.custom_cls.name=NativeDecisionDataset',
               'data.train_batch_size=1', 'data.micro_batch_size_per_gpu=1', 'data.max_length=16384',
               'data.max_token_len_per_gpu=8192', 'data.use_dynamic_bsz=true', 'data.truncation=error',
               f'model.path={MODEL}', 'model.external_lib=industrial_agent.training.verl_4b_numeric_candidate_20261113',
               'model.enable_gradient_checkpointing=true', 'model.use_remove_padding=true', 'model.use_fused_kernels=true',
               '+model.override_config.attn_implementation=flash_attention_2', '+model.override_config.use_cache=false',
               'model.lora_rank=8', 'model.lora_alpha=16', 'model.target_modules=[q_proj,v_proj]',
               'model.fused_kernel_options.impl_backend=torch', 'engine.strategy=fsdp2', 'engine.model_dtype=bfloat16',
               'engine.dtype=bfloat16', 'engine.ulysses_sequence_parallel_size=2', 'engine.use_torch_compile=false',
               'optim.optimizer_impl=industrial_agent.training.fp32_master_adamw_candidate',
               'optim.optimizer=FP32MasterAdamW', 'optim.lr=0.0001', 'optim.lr_scheduler_type=constant',
               'optim.clip_grad=1.0', 'trainer.logger=[console]', 'trainer.total_epochs=1', 'trainer.total_training_steps=2',
               'trainer.seed=73', 'trainer.save_freq=1', 'trainer.test_freq=-1', f'trainer.default_local_dir={destination}']
    if branch == 'continuous':
        command.append('trainer.resume_mode=disable')
    else:
        target = scratch / 'continuous/global_step_1'
        command.extend(['trainer.resume_mode=resume_path', f'trainer.resume_from_path={target}'])
    write(output / (branch + '.command.json'), command)
    env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'WANDB_MODE': 'disabled',
           'OMP_NUM_THREADS': '2', 'MKL_NUM_THREADS': '2', 'TOKENIZERS_PARALLELISM': 'false',
           **plan['numerical_environment'], 'AOB_SFT_PREFLIGHT_SEED': str(plan['seed']), 'UCX_VFS_ENABLE': 'n',
           'HYDRA_FULL_ERROR': '1', 'CUDA_VISIBLE_DEVICES': '0,1', 'CC': 'gcc', 'CXX': 'g++'}
    with (output / (branch + '.log')).open('x') as stream:
        subprocess.run(command, check=True, cwd=destination.parent, stdout=stream, stderr=subprocess.STDOUT, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('prepare', 'continuous', 'resume'))
    parser.add_argument('output', type=Path)
    parser.add_argument('--data', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if args.mode == 'prepare':
        print(json.dumps(prepare(args.data, output), ensure_ascii=False), flush=True)
        return
    plan = read(output / 'plan.json')
    verify_files(plan['sources_sha256'])
    run(output, plan, args.mode)


if __name__ == '__main__':
    main()
