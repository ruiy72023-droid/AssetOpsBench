"""Validate and tokenize admitted whole episodes for the new native protocol.

No model training, remote API, label repair, truncation or old-data mixing.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from industrial_agent.system_agents.data import encode_native_decision, sha
from industrial_agent.system_agents import VERSION

MODEL = ROOT.parent / 'Qwen3-8B/b968826d9c46dd6066d109eabc6255188de91218'


def validate_rows(rows):
    if not rows:
        raise ValueError('no admitted decisions')
    groups, episodes = {}, {}
    for row in rows:
        split = row['split']
        if split not in {'train', 'validation'} or row['task_id'].startswith(('normal_dev_', 'normal_test_')):
            raise ValueError('evaluation decision cannot enter native training data')
        if row.get('enable_thinking') is not True:
            raise ValueError('native thinking protocol changed')
        for registry, key in [(groups, row['condition_group']), (episodes, row['episode_id'])]:
            if key in registry and registry[key] != split:
                raise ValueError('whole condition group or episode crosses training/validation')
            registry[key] = split
        calls = row['assistant'].get('tool_calls') or []
        if len(calls) != 1:
            raise ValueError('admitted coordinator label must choose exactly one high-level native tool')
        call = calls[0]['function']
        tools = {t['function']['name']: t['function']['parameters'] for t in row['tools']}
        if call['name'] not in tools:
            raise ValueError('invalid tool label excludes this whole episode; never repair it')
        args = call['arguments']
        if isinstance(args, str):
            args = json.loads(args)
        Draft202012Validator(tools[call['name']]).validate(args)
    if set(episodes.values()) != {'train', 'validation'}:
        raise ValueError('need admitted complete episodes in both fixed splits')
    return {'episodes': len(episodes), 'condition_groups': len(groups),
            'episodes_by_split': {split: sum(s == split for s in episodes.values()) for split in ['train', 'validation']}}


def prepare(source, output, model=MODEL):
    source, output, model = Path(source).resolve(), Path(output).resolve(), Path(model).resolve()
    if output.exists():
        raise ValueError('preserve previously rendered datasets')
    card_path = source / 'data_card.json'
    card = json.loads(card_path.read_text())
    data = source / 'decisions.jsonl'
    if (card.get('status') != 'accepted_whole_episodes_before_tokenization'
            or card.get('protocol') != VERSION
            or card.get('formal_training_activated') is not False
            or sha(data) != card.get('data_sha256')):
        raise ValueError('exact independently admitted whole-episode source required')
    rows = [json.loads(line) for line in data.read_text().splitlines()]
    overview = validate_rows(rows)
    for row in rows:
        if len(row['audit_sha256']) != 64 or len(row['result_sha256']) != 64:
            raise ValueError('original episode source hashes required')
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(model, local_files_only=True)
    encoded = [dict(encode_native_decision(tokenizer, row, context_limit=32768),
                    episode_id=row['episode_id'], decision_index=row['decision_index'],
                    split=row['split'], condition_group=row['condition_group'],
                    audit_sha256=row['audit_sha256'], audit_call_id=row['audit_call_id'])
               for row in rows]
    output.mkdir(parents=True)
    files = {}
    for split in ['train', 'validation']:
        path = output / (split + '.tokens.jsonl')
        path.write_text(''.join(json.dumps(r) + '\n' for r in encoded if r['split'] == split))
        files[path.name] = sha(path)
    longest = max(encoded, key=lambda r: len(r['input_ids']))
    result = {'status': 'accepted_native_token_data', 'protocol': card['protocol'],
              'rows': len(rows), **overview, 'token_files_sha256': files,
              'source_data_sha256': sha(data), 'source_card_sha256': sha(card_path),
              'tokenizer_files_sha256': {str(p): sha(p) for p in model.glob('*')
                  if p.name in {'tokenizer.json', 'tokenizer_config.json', 'config.json', 'vocab.json', 'merges.txt'}},
              'max_sequence_tokens': len(longest['input_ids']),
              'longest_source': {k: longest[k] for k in ['episode_id', 'decision_index', 'audit_call_id']},
              'prompt_tokens_supervised': 0, 'native_tool_labels_valid': True,
              'truncation': False, 'formal_training_activated': False,
              'training_pending': ['actual 8B numerical/capacity and checkpoint-resume checks',
                                   'accepted concrete SFT configuration and checkpoint selection policy'],
              'script_sha256': sha(__file__)}
    (output / 'token_data_card.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model', type=Path, default=MODEL)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output, args.model), ensure_ascii=False))
