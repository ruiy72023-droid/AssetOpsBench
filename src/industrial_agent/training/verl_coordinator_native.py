"""Read source-bound coordinator tokens directly into the official VeRL SFT trainer."""
import hashlib
import json
import math
import os
from pathlib import Path
import random

import torch


FIELDS = ('input_ids', 'attention_mask', 'position_ids', 'loss_mask')


class NativeDecisionDataset(torch.utils.data.Dataset):
    def __init__(self, parquet_files, tokenizer, config, max_samples=-1):
        if isinstance(parquet_files, str):
            parquet_files = [parquet_files]
        if config.pad_mode != 'no_padding' or config.truncation != 'error':
            raise ValueError('native decisions require no padding and exact, untruncated sequences')
        self.rows = []
        for filename in parquet_files:
            with Path(filename).open() as stream:
                for line in stream:
                    row = json.loads(line)
                    ids, mask = row['input_ids'], row['loss_mask']
                    n = len(ids)
                    supervised = row['supervised_tokens']
                    if (not 0 < supervised < n <= config.max_length
                            or mask != [0] * (n - supervised) + [1] * supervised
                            or row['position_ids'] != list(range(n)) or row['attention_mask'] != [1] * n
                            or min(ids) < 0 or max(ids) >= len(tokenizer)
                            or row['runtime_outcome'] != 'runtime_accepted'):
                        raise ValueError('native sequence, position, or masked supervision differs from its contract')
                    self.rows.append({k: torch.tensor(row[k], dtype=torch.long) for k in FIELDS})
        if max_samples >= 0:
            self.rows = self.rows[:max_samples]
        if not self.rows:
            raise ValueError('no exact coordinator decision samples')

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        return self.rows[index]


def observe_batch(method, phase):
    def measured(data, loss_function):
        ids, mask = (data[k].values().detach().cpu().numpy() for k in ('input_ids', 'loss_mask'))
        signature = hashlib.sha256(ids.tobytes() + mask.tobytes()).hexdigest()
        device = torch.cuda.current_device()
        torch.cuda.reset_peak_memory_stats(device)
        result = method(data=data, loss_function=loss_function)
        torch.cuda.synchronize(device)
        metrics = result.get('metrics', {})
        loss = metrics.get('loss', [])
        loss = [loss] if isinstance(loss, (float, int)) else loss
        grad = metrics.get('grad_norm')
        if (any(not math.isfinite(x) for x in loss)
                or (grad is not None and (not math.isfinite(grad) or grad <= 0))):
            raise ValueError('preflight observed nonfinite loss, nonfinite gradient or zero update gradient')
        print('AOB_PREFLIGHT ' + json.dumps({'phase': phase, 'rank': int(os.environ['RANK']),
              'tokens': len(ids), 'supervised_tokens': int(mask.sum()), 'batch_sha256': signature,
              'peak_allocated_bytes': torch.cuda.max_memory_allocated(device),
              'peak_reserved_bytes': torch.cuda.max_memory_reserved(device),
              'loss': loss, 'grad_norm': grad}), flush=True)
        return result
    return measured


def worker():
    import numpy as np
    from verl.trainer.sft_trainer import SFTTrainer, main

    seed = int(os.environ['AOB_SFT_PREFLIGHT_SEED'])
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True)
    original = SFTTrainer._init_engine

    def initialize(trainer):
        original(trainer)
        trainer.engine.train_batch = observe_batch(trainer.engine.train_batch, 'train')
        trainer.engine.infer_batch = observe_batch(trainer.engine.infer_batch, 'validation')

    SFTTrainer._init_engine = initialize
    main()


if __name__ == '__main__':
    worker()
