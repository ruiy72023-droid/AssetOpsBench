"""Audit exact candidate tokenization using the native Verl dataset; no training.

Outputs go to a new local directory. Candidate status and formal gates are not
changed by a successful format audit.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from transformers import AutoTokenizer
from omegaconf import OmegaConf
from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'configs/industrial/verl_4b_candidate_20261111.json'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text())
    raw = (ROOT / config['data_path']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != config['data_sha256']:
        raise ValueError('candidate data identity mismatch')
    output = Path(args.output).resolve()
    if str(output).startswith('/opt/data/private/'):
        raise ValueError('use local storage for the working audit')
    output.mkdir(parents=True, exist_ok=False)
    samples = [json.loads(line) for line in raw.splitlines()]
    if any(row['split'] != 'train' or any(m['role'] == 'assistant' for m in row['messages']) for row in samples):
        raise ValueError('invalid split or assistant in prompt')
    rows = [{'messages': row['messages'] + [{'role': 'assistant', 'content': row['completion']}],
             'enable_thinking': False, 'episode_id': row['episode_id']} for row in samples]
    parquet = output / 'candidate.parquet'
    pd.DataFrame(rows).to_parquet(parquet, index=False)
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    dataset = MultiTurnSFTDataset(str(parquet), tokenizer, OmegaConf.create({
        'max_length': config['context'], 'truncation': 'error', 'pad_mode': 'no_padding'}))
    lengths, prompts, supervised = [], [], []
    for index, row in enumerate(rows):
        sample = dataset[index]
        ids, mask = sample['input_ids'].tolist(), sample['loss_mask'].tolist()
        prompt = tokenizer.apply_chat_template(row['messages'][:-1], tokenize=True,
                                               add_generation_prompt=True, enable_thinking=False)
        expected = tokenizer.encode(row['messages'][-1]['content'], add_special_tokens=False) + [tokenizer.eos_token_id]
        if ids[:len(prompt)] != prompt or any(mask[:len(prompt)]) or not any(mask[len(prompt):]):
            raise ValueError(f'prompt/mask mismatch at row {index}')
        if ids[len(prompt):len(prompt)+len(expected)] != expected or not all(mask[len(prompt):len(prompt)+len(expected)]):
            raise ValueError(f'action/mask mismatch at row {index}')
        if len(prompt) + 1024 > config['context']:
            raise ValueError(f'output reserve overflow at row {index}')
        lengths.append(len(ids)); prompts.append(len(prompt)); supervised.append(sum(mask))
    result = {'model': config['model'], 'revision': config['model_revision'],
              'data_sha256': config['data_sha256'], 'rows': len(rows),
              'max_length': max(lengths), 'max_prompt': max(prompts),
              'supervised_tokens': sum(supervised), 'context': config['context'],
              'prompt_and_action_mask_verified': True, 'truncation': False,
              'scope': 'format audit only; data and formal SFT not accepted'}
    (output / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
