"""Audited official VeRL SFT for the fixed native coordinator splits."""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
from time import perf_counter

import torch
from torch.utils.data import DistributedSampler
from torchdata.stateful_dataloader import StatefulDataLoader


def tensor_signature(ids, mask):
    return sha256(ids.detach().cpu().numpy().tobytes() + mask.detach().cpu().numpy().tobytes()).hexdigest()


def dataset_signatures(dataset):
    return [tensor_signature(row['input_ids'], row['loss_mask']) for row in dataset]


def loader(dataset, *, pad_mode, shuffle, seed):
    from verl.utils.dataset.dataset_utils import SFTTensorCollator

    sampler = DistributedSampler(dataset, num_replicas=1, rank=0, shuffle=shuffle, seed=seed, drop_last=False)
    return sampler, StatefulDataLoader(dataset, batch_size=1, sampler=sampler, num_workers=0,
                                       collate_fn=SFTTensorCollator(pad_mode), drop_last=False)


def batch_signature(data):
    return tensor_signature(data['input_ids'].values(), data['loss_mask'].values())


def weighted_validation(rows):
    count = sum(row['supervised_tokens'] for row in rows)
    if not count:
        raise ValueError('no effective validation target tokens')
    return math.fsum(row['loss'] * row['supervised_tokens'] for row in rows) / count


def write(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


class TrainingAudit:
    def __init__(self, frozen, output, primary):
        self.frozen, self.output, self.primary = frozen, output, primary
        self.step = 0
        self.seen_training = []
        self.validation = []
        self.validation_steps_done = []

    def train(self, method):
        def measured(data, loss_function):
            signature = batch_signature(data)
            order = self.frozen['training_order'][self.step // self.frozen['steps_per_epoch']]
            if signature != order[self.step % self.frozen['steps_per_epoch']]:
                raise ValueError('training loader differs from the frozen complete permutation')
            begin = perf_counter()
            result = method(data=data, loss_function=loss_function)
            self.step += 1
            self.seen_training.append(signature)
            if self.primary:
                loss = result['metrics']['loss']
                norm = result['metrics']['grad_norm']
                if not (loss and all(math.isfinite(x) for x in loss) and math.isfinite(norm) and norm > 0):
                    raise ValueError('training step has missing, zero or nonfinite update evidence')
                print('AOB_SFT_STEP ' + json.dumps({'step': self.step, 'batch_sha256': signature,
                      'input_tokens': data['input_ids'].values().numel(), 'loss': sum(loss), 'grad_norm': norm,
                      'update_seconds': perf_counter() - begin}), flush=True)
            return result
        return measured

    def infer(self, method):
        def measured(data, loss_function):
            signature = batch_signature(data)
            expected = self.frozen['validation_order'][len(self.validation)]
            if signature != expected['batch_sha256']:
                raise ValueError('validation loader differs from the frozen complete split')
            begin = perf_counter()
            result = method(data=data, loss_function=loss_function)
            losses = result['metrics']['loss']
            count = int(data['loss_mask'].values().sum().item())
            if (count != expected['supervised_tokens'] or len(losses) != 1 or not math.isfinite(losses[0])):
                raise ValueError('validation batch did not score exactly the effective target tokens')
            loss = losses[0]
            self.validation.append({**expected, 'loss': loss, 'seconds': perf_counter() - begin})
            all_rows = self.frozen['validation_order']
            total = self.frozen['validation_supervised_tokens']
            # Official VeRL averages this list. Weight its contributions by the exact active-token denominator.
            result['metrics']['loss'] = [loss * count * len(all_rows) / total]
            if len(self.validation) == len(all_rows):
                self.finish_validation(total)
            return result
        return measured

    def finish_validation(self, total):
        rows = self.validation
        if self.step not in self.frozen['validation_steps'] or sum(r['supervised_tokens'] for r in rows) != total:
            raise ValueError('validation was performed at an unexpected step or changed coverage')
        if self.primary:
            by_group = {}
            for group in sorted({r['mechanism'] for r in rows}):
                group_rows = [r for r in rows if r['mechanism'] == group]
                by_group[group] = {'rows': len(group_rows), 'supervised_tokens': sum(r['supervised_tokens'] for r in group_rows),
                                   'mean_nll': weighted_validation(group_rows)}
            report = {'step': self.step, 'decisions': len(rows), 'supervised_tokens': total,
                      'mean_token_nll': weighted_validation(rows), 'by_mechanism': by_group, 'decisions_detail': rows,
                      'seconds': math.fsum(r['seconds'] for r in rows)}
            write(self.output / f'validation_{self.step}.json', report)
            print('AOB_SFT_VALIDATION ' + json.dumps({k: v for k, v in report.items() if k != 'decisions_detail'}), flush=True)
        self.validation_steps_done.append(self.step)
        self.validation = []

    def checkpoint(self, method):
        def measured(step):
            span = self.frozen['steps_per_epoch']
            order = self.frozen['training_order'][(step - 1) // span]
            if step != self.step or self.seen_training[-span:] != order or step not in self.validation_steps_done:
                raise ValueError('checkpoint requires a complete audited epoch and its complete validation pass')
            begin = perf_counter()
            result = method(step=step)
            if self.primary:
                write(self.output / f'checkpoint_{step}.json', {'step': step, 'train_rows': span,
                      'train_supervised_tokens': self.frozen['training_supervised_tokens'], 'seconds': perf_counter() - begin})
            return result
        return measured


def worker():
    import numpy as np
    from verl.trainer import sft_trainer
    from verl.utils import tensordict_utils as tu

    output = Path(os.environ['AOB_FORMAL_SFT_DIR'])
    manifest_bytes = (output / 'manifest.json').read_bytes()
    if sha256(manifest_bytes).hexdigest() != os.environ['AOB_FORMAL_SFT_MANIFEST_SHA256']:
        raise ValueError('formal worker requires the exact frozen launcher scope')
    frozen = json.loads(manifest_bytes)
    if not frozen['formal_sft_authorized'] or int(os.environ['WORLD_SIZE']) != 2:
        raise ValueError('formal worker requires the authorized two-card run')
    seed = frozen['seed']
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True)

    class CoordinatorSFTTrainer(sft_trainer.SFTTrainer):
        def _build_dataloader(self):
            if (self.config.data.train_batch_size != 1 or self.engine.get_data_parallel_size() != 1
                    or self.config.data.pad_mode != 'no_padding' or self.config.trainer.seed != seed):
                raise ValueError('frozen sample-wise sequence-parallel loader changed')
            self.global_batch_size = 1
            self.train_batch_size_per_dp = 1
            self.train_sampler, self.train_dataloader = loader(self.train_dataset, pad_mode='no_padding', shuffle=True, seed=seed)
            self.val_sampler, self.val_dataloader = loader(self.val_dataset, pad_mode='no_padding', shuffle=False, seed=seed)
            if (dataset_signatures(self.train_dataset) != frozen['train_dataset_signatures'] or
                    dataset_signatures(self.val_dataset) != [r['batch_sha256'] for r in frozen['validation_order']]):
                raise ValueError('formal loader read different native sequences or masks')

        def fit(self):
            primary = self.engine.is_mp_src_rank_with_outputs()
            if self.resume_global_step or self.total_training_steps != frozen['total_updates']:
                raise ValueError('formal initial launch must start from the frozen base and update count')
            audit = TrainingAudit(frozen, output, primary)
            self.engine.train_batch = audit.train(self.engine.train_batch)
            self.engine.infer_batch = audit.infer(self.engine.infer_batch)
            self.ckpt_handler.save_checkpoint = audit.checkpoint(self.ckpt_handler.save_checkpoint)
            meta = {'use_remove_padding': self.config.model.use_remove_padding, 'use_dynamic_bsz': self.config.data.use_dynamic_bsz,
                    'max_token_len_per_gpu': self.config.data.max_token_len_per_gpu, 'micro_batch_size_per_gpu': 1,
                    'temperature': 1.0, 'global_batch_size': 1, 'pad_mode': 'no_padding',
                    'pad_token_id': self.model_config.tokenizer.pad_token_id}
            for batch in self.val_dataloader:
                with self.engine.eval_mode():
                    data = tu.get_tensordict(tensor_dict=batch, non_tensor_dict=meta)
                    self.engine.infer_batch(data=data, loss_function=self.loss_fn)
            torch.distributed.barrier()
            return super().fit()

    sft_trainer.SFTTrainer = CoordinatorSFTTrainer
    sft_trainer.main()


if __name__ == '__main__':
    worker()
