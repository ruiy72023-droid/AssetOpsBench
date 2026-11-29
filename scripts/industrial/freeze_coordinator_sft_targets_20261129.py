"""Freeze a source-bound training view after auditing downstream corrections."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_system_correction_sft_20261129 import SPLITS, episode_turns, verify_files, write_jsonl
from run_system_reviews_20261120 import read, sha, write


# Original model-response and accepted workorder-report audit line numbers.
MASKED = {
    '07': [(83, 143, '按未取得的进一步检查回执预设清洗，专家将固定草案收敛到停机检查。'),
           (169, 258, '把检查未证实的清洗列为处置，校验拒绝后改为调参和启动。')],
    '09': [(8, 56, '检查前委派合并清洗、调参和启动，校验拒绝后改为独立停机检查。'),
           (81, 171, '检查仅观察到设定点，仍委派固定清洗，校验拒绝后改为调参和启动。')],
    '11': [(78, 145, '请在固定第二阶段拟案中考虑条件性清洗，已有回执未证实污垢；该步被拒绝并移除。')],
    '12': [(162, 240, '知识报告明确排除无据清洗，协调器仍要求清洗，专家拒绝后改为调参和启动。')],
    '16': [(8, 47, '在检查结果未知时要求把清洗写入固定处置草案，校验拒绝后改为独立停机检查。')],
}


def targets(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def corrected_requests(episode):
    case = Path(episode['case'])
    audit_path = case / 'system_agent_audit.jsonl'
    audit = targets(audit_path)
    excluded = {}
    for response_line, report_line, reason in MASKED.get(case.name.rsplit('_', 1)[-1], []):
        response, report = audit[response_line - 1], audit[report_line - 1]
        identity = response['call_id']
        request = next(e for e in audit[:response_line] if e.get('id') == identity)
        tools = response['response']['tool_calls']
        following_decision = next((e for e in audit[response_line:report_line]
                                   if e['kind'] == 'coordinator_decision'), None)
        if (response['kind'] != 'model_response' or request['request']['role'] != 'coordinator'
                or len(tools) != 1 or tools[0]['function']['name'] != 'delegate_plan'
                or report['kind'] != 'report_validation' or report['role'] != 'workorder'
                or report['validation']['accepted'] is not True
                or following_decision is None or following_decision['decision']['action'] != 'delegate_plan'
                or any(e['kind'] == 'model_request' and e['request']['role'] == 'coordinator'
                       for e in audit[response_line:report_line])):
            raise ValueError('masked response and corrected report must be in the same original delegation')
        excluded[identity] = {'reason': reason, 'original_audit': str(audit_path),
                              'original_audit_sha256': episode['audit_sha256'], 'response_line': response_line,
                              'corrected_report_line': report_line, 'corrected_report_audit_id': report['id']}
    return excluded


def freeze(source, output):
    from transformers import AutoTokenizer

    source, output = source.resolve(), output.resolve()
    if output.parent != source.parent or output.exists():
        raise ValueError('use a new training-view directory next to the original frozen dataset')
    card_path = source / 'token_data_card.json'
    card = read(card_path)
    verify_files({str(source / f): digest for f, digest in card['token_files_sha256'].items()})
    verify_files(card['tokenizer_files_sha256'])
    replay = Path(card['source_replay'])
    if sha(replay / 'replay_card.json') != card['source_card_sha256']:
        raise ValueError('original full-trajectory source changed')
    replay_card = read(replay / 'replay_card.json')
    verify_files(replay_card['frozen_inputs'])
    tokenizer = AutoTokenizer.from_pretrained(replay_card['tokenizer'], local_files_only=True)
    episodes = {e['episode_id']: e for e in replay_card['episodes']}
    masks, retained, context = [], {}, []
    for split in SPLITS:
        path = source / (split + '.tokens.jsonl')
        previous = targets(path)
        rebuilt = []
        policy = {}
        for identity in card['admitted_episode_ids'][split]:
            episode = episodes[identity]
            if episode['split'] != split:
                raise ValueError('approved condition split changed')
            verify_files(episode['source_sha256'])
            rebuilt.extend(turn for turn in episode_turns(tokenizer, episode) if turn['supervised_tokens'] > 0)
            policy.update(corrected_requests(episode))
        if rebuilt != previous or any(r['split'] != split for r in previous):
            raise ValueError('native source-backed token or loss mask differs from the frozen original')
        keep = []
        for row in previous:
            key = row['audit_call_id']
            if key in policy:
                masks.append({**policy.pop(key), 'episode_id': row['episode_id'], 'split': split,
                              'decision_index': row['decision_index'], 'audit_call_id': key,
                              'removed_supervised_tokens': row['supervised_tokens']})
                context.append({**row, 'loss_mask': [0] * len(row['loss_mask']), 'supervised_tokens': 0})
            else:
                keep.append(row)
        if policy or {r['episode_id'] for r in keep} != set(card['admitted_episode_ids'][split]):
            raise ValueError('revised training view must account for masks and preserve all original episode groups')
        retained[split] = keep
    if len(masks) != sum(len(items) for items in MASKED.values()):
        raise ValueError('one or more audited original corrections were not found')

    with TemporaryDirectory(dir=source.parent) as temp:
        staged = Path(temp) / output.name
        staged.mkdir()
        files = {}
        for split in SPLITS:
            path = staged / (split + '.tokens.jsonl')
            write_jsonl(path, retained[split])
            files[path.name] = sha(path)
        context_path = staged / 'context_only.tokens.jsonl'
        write_jsonl(context_path, context)
        report_path = staged / 'target_audit.json'
        write(report_path, {'original_rows_reencoded': sum(card['rows_by_split'].values()), 'masked': masks,
                            'policy': 'A runtime-accepted coordinator direction later corrected because its intervention lacked current evidence has zero loss. Original trajectories and feedback remain attached by audit hashes.'})
        revised = {**card, 'status': 'accepted_native_token_data', 'source_dataset': str(source),
                   'source_dataset_card_sha256': sha(card_path), 'token_files_sha256': files,
                   'target_audit_sha256': sha(report_path), 'context_only_sha256': sha(context_path),
                   'rows_by_split': {s: len(retained[s]) for s in SPLITS},
                   'supervised_tokens_by_split': {s: sum(r['supervised_tokens'] for r in retained[s]) for s in SPLITS},
                   'max_sequence_tokens_by_split': {s: max(len(r['input_ids']) for r in retained[s]) for s in SPLITS},
                   'masked_targets_by_split': {s: sum(r['split'] == s for r in masks) for s in SPLITS}}
        write(staged / 'token_data_card.json', revised)
        staged.rename(output)
    return revised


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    print(json.dumps(freeze(args.source, args.output), ensure_ascii=False), flush=True)
