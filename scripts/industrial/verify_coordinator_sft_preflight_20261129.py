"""Check real native coordinator preflight updates and the restarted second step."""
from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path

import torch

from freeze_coordinator_sft_targets_20261129 import targets
from prepare_system_correction_sft_20261129 import verify_files
from run_system_reviews_20261120 import read, sha, write


def local_tensor(value):
    return value.to_local() if hasattr(value, 'to_local') else value


def load(path):
    return torch.load(path, map_location='cpu', weights_only=False, mmap=True)


def difference(first, second):
    a, b = local_tensor(first), local_tensor(second)
    if a.shape != b.shape or a.dtype != b.dtype or not torch.isfinite(a).all() or not torch.isfinite(b).all():
        raise ValueError('checkpoint tensors must use consistent finite values')
    return float((a.float() - b.float()).abs().max()) if a.numel() else 0.


def observations(output, plan):
    reports = {}
    for branch in ('continuous', 'resume'):
        text = (output / (branch + '.log')).read_text()
        records = defaultdict(list)
        for line in text.splitlines():
            _, marker, event = line.partition('AOB_PREFLIGHT ')
            if marker:
                row, _ = json.JSONDecoder().raw_decode(event)
                records[row['phase'], row['rank']].append(row)
        reports[branch] = records
        if branch == 'resume' and any('Loaded ' + label not in text
                                       for label in ('model', 'optimizer', 'rng', 'lr_scheduler')):
            raise ValueError('restart did not report restoring all checkpoint components')
    samples = {}
    for split in ('train', 'validation'):
        samples[split] = {}
        for row in targets(output / (split + '.probe.jsonl')):
            raw = b''.join(torch.tensor(row[k], dtype=torch.long).numpy().tobytes() for k in ('input_ids', 'loss_mask'))
            samples[split][sha256(raw).hexdigest()] = (len(row['input_ids']), row['supervised_tokens'])
    first, second = reports['continuous'], reports['resume']
    gpu_peaks = []
    for rank in range(2):
        a, b = first['train', rank], second['train', rank]
        va, vb = first['validation', rank], second['validation', rank]
        if (len(a) != plan['total_updates'] or len(b) != 1 or len(va) != 1 or len(vb) != 1
                or {r['batch_sha256'] for r in a} != set(samples['train'])
                or a[-1]['batch_sha256'] != b[0]['batch_sha256']
                or va[0]['batch_sha256'] != vb[0]['batch_sha256']
                or any(samples['train'][r['batch_sha256']] != (r['tokens'], r['supervised_tokens']) for r in a + b)
                or any(samples['validation'][r['batch_sha256']] != (r['tokens'], r['supervised_tokens']) for r in va + vb)):
            raise ValueError('real sample, token mask or restarted dataloader position does not match the plan')
        gpu_peaks.append({'rank': rank, 'peak_allocated_bytes': max(r['peak_allocated_bytes'] for r in a+b+va+vb),
                          'peak_reserved_bytes': max(r['peak_reserved_bytes'] for r in a+b+va+vb)})
    a, b = first['train', 0], second['train', 0]
    vl, vr = first['validation', 0][0]['loss'], second['validation', 0][0]['loss']
    train_a, train_b = a[-1]['loss'], b[0]['loss']
    grads = [a[0]['grad_norm'], a[-1]['grad_norm'], b[0]['grad_norm']]
    if (not all(x and all(math.isfinite(y) for y in x) for x in (a[0]['loss'], train_a, train_b, vl, vr))
            or not all(x is not None and math.isfinite(x) and x > 0 for x in grads)):
        raise ValueError('actual loss and gradient observations are required')
    return {'gpu_peaks': gpu_peaks, 'step1_loss': sum(a[0]['loss']), 'step1_gradient_norm': grads[0],
            'step2_continuous_loss': sum(train_a), 'step2_resumed_loss': sum(train_b),
            'step2_gradient_norms': grads[1:], 'train_loss_abs_difference': abs(sum(train_a) - sum(train_b)),
            'validation_loss_abs_difference': abs(sum(vl) - sum(vr)), 'validation_loss': sum(vl),
            'max_trained_tokens': max(r['tokens'] for r in a), 'max_validated_tokens': first['validation', 0][0]['tokens']}


def compare_rank(scratch, rank):
    first = scratch / 'continuous/global_step_1'
    continuous = scratch / 'continuous/global_step_2'
    resumed = scratch / 'resume/global_step_2'
    dirs = (first, continuous, resumed)
    suffix = f'_world_size_2_rank_{rank}.pt'
    m1, m2, mr = (load(d / ('model' + suffix)) for d in dirs)
    keys = [k for k in m1 if '.lora_' in k]
    if not keys or m1.keys() != m2.keys() or m2.keys() != mr.keys():
        raise ValueError('adapter and base parameter identities must hold across saves')
    b_keys = [k for k in keys if '.lora_B' in k]
    step1_nonzero = sum(int(torch.count_nonzero(local_tensor(m1[k]))) for k in b_keys)
    step2_update = max(difference(m1[k], m2[k]) for k in keys)
    adapter_error = max(difference(m2[k], mr[k]) for k in keys)
    base_keys = set(m1) - set(keys)
    if not base_keys or not all(torch.equal(local_tensor(m1[k]), local_tensor(m2[k])) and
                                torch.equal(local_tensor(m2[k]), local_tensor(mr[k])) for k in base_keys):
        raise ValueError('an underlying base weight changed during coordinator LoRA preflight')
    del m1, m2, mr
    o1, o2, or_ = (load(d / ('optim' + suffix)) for d in dirs)
    if (not len(o1['state']) == len(keys) or o1['state'].keys() != o2['state'].keys()
            or o2['state'].keys() != or_['state'].keys() or o2['param_groups'] != or_['param_groups']):
        raise ValueError('optimizer must hold exactly the coordinator adapter states')
    errors = []
    for k in o1['state']:
        s1, s2, sr = (o['state'][k] for o in (o1, o2, or_))
        if (s1['step'], s2['step'], sr['step']) != (1, 2, 2):
            raise ValueError('checkpoint optimizer did not advance exactly twice')
        for field in ('master', 'exp_avg', 'exp_avg_sq'):
            if any(local_tensor(s[field]).dtype != torch.float32 for s in (s1, s2, sr)):
                raise ValueError('preflight requires FP32 master and Adam states')
            errors.append(difference(s2[field], sr[field]))
    e1, e2, er = (load(d / ('extra_state' + suffix)) for d in dirs)
    if (e1['lr_scheduler']['last_epoch'] + 1 != e2['lr_scheduler']['last_epoch']
            or e2['lr_scheduler'] != er['lr_scheduler']
            or any(not {'cpu', 'cuda', 'numpy', 'random'} <= set(e['rng']) for e in (e1, e2, er))):
        raise ValueError('scheduler or RNG state is missing or failed checkpoint continuation')
    return {'rank': rank, 'adapter_tensor_count': len(keys), 'step1_lora_b_nonzero': step1_nonzero,
            'step2_adapter_update_max_abs': step2_update, 'adapter_max_abs_difference': adapter_error,
            'optimizer_max_abs_difference': max(errors), 'base_tensors_equal': len(base_keys),
            'scheduler_equal': True, 'rng_state_saved': True}


def verify(output):
    torch.set_num_threads(4)
    plan = read(output / 'plan.json')
    verify_files(plan['sources_sha256'])
    metrics = observations(output, plan)
    ranks = [compare_rank(Path(plan['local_checkpoints']), rank) for rank in range(2)]
    passed = (metrics['train_loss_abs_difference'] <= plan['loss_atol']
              and metrics['validation_loss_abs_difference'] <= plan['loss_atol']
              and all(r['step1_lora_b_nonzero'] > 0 and r['step2_adapter_update_max_abs'] > 0
                      and r['adapter_max_abs_difference'] <= plan['adapter_atol']
                      and r['optimizer_max_abs_difference'] <= plan['optimizer_atol'] for r in ranks))
    result = {'passed': passed, 'plan_sha256': sha(output / 'plan.json'), 'metrics': metrics,
              'checkpoint_comparisons': ranks, 'formal_training_activated': False,
              'verification_source_sha256': sha(__file__),
              'run_files_sha256': {p: sha(output / p) for p in ('continuous.log', 'resume.log',
                                   'continuous.command.json', 'resume.command.json')}}
    write(output / 'verification.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = verify(args.output)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    raise SystemExit(not result['passed'])
