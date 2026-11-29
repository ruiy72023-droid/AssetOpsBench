"""Replay the closed teacher collection and gate correction SFT on independent review."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_system_sft_20261120 import MODEL, ROOT
from run_system_reviews_20261120 import adjudicate, check, read, sha, write
from industrial_agent.system_agents import correction_data, data


SPLITS = ('train', 'validation')
DEV = ROOT / 'artifacts/industrial/system_agents_20261120/v4_completion_workorder_budget/base_dev9'
OUTCOME_COUNTS = ('runtime_accepted', 'tool_rejected', 'action_rejected')


def tokenizer_sources(model):
    return {str(model / name): sha(model / name) for name in ('tokenizer.json', 'tokenizer_config.json',
                                                               'vocab.json', 'merges.txt', 'config.json')}


def verify_files(files):
    for path, expected in files.items():
        if sha(path) != expected:
            raise ValueError(f'frozen input changed: {path}')


def write_jsonl(path, rows):
    with path.open('x') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def actor_episodes(operation):
    manifest, summary = (read(operation / name) for name in ('manifest.json', 'summary.json'))
    closed = read(operation / 'OPERATION_CLOSED.json')
    records = {record['run_id']: record for record in summary['records']}
    if (manifest['split'] != 'collection' or manifest['coordinator'] != 'teacher'
            or closed['summary_sha256'] != sha(operation / 'summary.json')
            or len(records) != len(summary['records']) or len(records) != len(manifest['cases'])
            or len(records) != summary['expected_n'] or summary['unstarted_count'] != 0
            or sum(record['program_success'] for record in records.values()) != summary['program_success_count']):
        raise ValueError('complete frozen teacher collection required')
    groups, seen = {}, set()
    for item in manifest['cases']:
        case = Path(item['path'])
        plan = read(case / 'plan.json')
        checkpoint = case / 'checkpoint/manifest.json'
        checkpoint_manifest = read(checkpoint)
        run_id = plan['run_id']
        score = records[run_id]
        split = plan['private']['split']
        group = plan['private']['condition_group']
        task_id = plan['public']['task_id']
        if (case.resolve().parent != operation or run_id in seen or split not in SPLITS
                or groups.setdefault(group, split) != split or task_id != score['task_id']
                or plan['protocol'] != manifest['protocol'] or checkpoint_manifest['run_id'] != run_id
                or read(case / 'result.json')['success'] != score['program_success']):
            raise ValueError(f'inconsistent case, score, or condition split: {run_id}')
        seen.add(run_id)
        audit = case / 'system_agent_audit.jsonl'
        files = {str(case / 'plan.json'): item['plan_sha256'], str(case / 'result.json'): score['result_sha256'],
                 str(case / 'raw.json'): score['raw_sha256'], str(checkpoint): sha(checkpoint),
                 str(audit): checkpoint_manifest['files'][audit.name]}
        verify_files(files)
        yield {'episode_id': run_id, 'task_id': task_id, 'split': split, 'condition_group': group,
               'case': str(case), 'program_success': score['program_success'], 'source_sha256': files,
               'audit_sha256': files[str(audit)], 'result_sha256': score['result_sha256']}


def episode_turns(tokenizer, episode):
    case = Path(episode['case'])
    verify_files(episode['source_sha256'])
    with (case / 'system_agent_audit.jsonl').open() as stream:
        entries = [json.loads(line) for line in stream]
    scope = {key: episode[key] for key in ('episode_id', 'task_id', 'split', 'condition_group',
                                           'audit_sha256', 'result_sha256')}
    for row in correction_data.replay_turns(entries, program_success=episode['program_success']):
        encoded = correction_data.encode_correction_turn(tokenizer, row)
        yield {**scope, **{k: v for k, v in row.items() if k not in ('messages', 'tools', 'assistant')},
               **encoded}


def freeze_review_scope(replay_dir):
    import prepare_collection_review_20261128 as review_source

    replay_dir = replay_dir.resolve()
    card_path = replay_dir / 'replay_card.json'
    card = read(card_path)
    verify_files(card['frozen_inputs'])
    if (replay_dir / 'review_scope.json').exists() or card['decisions_sha256'] != sha(replay_dir / 'decisions.jsonl'):
        raise ValueError('use a complete replay with no existing review scope')
    operation = Path(card['actor_operation'])
    candidates = [e for e in card['episodes'] if e['episode_id'] in card['candidates_by_split'][e['split']]]
    if not candidates:
        raise ValueError('there are no complete candidates for independent review')
    execution = operation / 'independent_review_execution'
    manifest, plan = check(execution)
    original = read(plan['source_plan'])
    proof = read(Path(plan['source_plan']).parent / 'coverage_proof.json')
    previous = {e['episode_id']: e for e in plan['episodes']}
    rows_by_index = {row['rows'][0]: row for row in plan['cases']}
    if (sha(plan['source_plan']) != plan['source_plan_sha256'] or original['cases'] != plan['cases']
            or original['episodes'] != plan['episodes'] or len(previous) != len(plan['episodes'])
            or len(rows_by_index) != len(plan['cases'])):
        raise ValueError('previous review scope is inconsistent')

    cases, episodes, coverage = [], [], {}
    for episode in candidates:
        run_id = episode['episode_id']
        prior = previous[run_id]
        if any(prior[key] != episode[key] for key in ('task_id', 'result_sha256', 'audit_sha256')):
            raise ValueError(f'review source differs from replay for {run_id}')
        case = Path(episode['case'])
        verified_rows, files, verified_proof = review_source.episode(case, read(case / 'plan.json'),
                                                                     prior['rows_0based'][0])
        if (verified_rows != [rows_by_index[i] for i in prior['rows_0based']]
                or verified_proof != proof[run_id]
                or any(manifest['source_sha256'].get(path) != digest for path, digest in files.items())):
            raise ValueError(f'the original complete review payload changed for {run_id}')
        cases.extend(verified_rows)
        episodes.append(prior)
        coverage[run_id] = verified_proof

    if episodes != plan['episodes'] or cases != plan['cases']:
        # Freeze a new grant only if the complete-episode candidate set actually changes.
        source = operation / 'independent_review_correction_source_20261129'
        execution = operation / 'independent_review_correction_execution_20261129'
        source.mkdir()
        proof_path = source / 'coverage_proof.json'
        write(proof_path, coverage)
        source_plan = source / 'review_plan_NOT_AUTHORIZED.json'
        write(source_plan, {**original, 'episodes': episodes, 'cases': cases,
                            'source_files': {**original['source_files'], str(proof_path): sha(proof_path)}})
        review_source.executor.freeze(source_plan, execution)
        manifest, plan = check(execution)

    pages = sum(e['source_pages'] for e in coverage.values())
    total_bytes = sum(row['input_bytes'] for row in cases)
    if (len(cases) != pages + len(episodes) or len(cases) != manifest['calls']
            or total_bytes != manifest['sum_input_bytes'] or plan['cases'] != cases
            or (execution / 'execution_started.json').exists()):
        raise ValueError('independent review must bind all candidate episodes and both splits before egress')
    scope = {'review_operation_id': manifest['operation_id'], 'review_execution': str(execution),
             'review_manifest_sha256': sha(execution / 'manifest.json'), 'review_plan_sha256': sha(execution / 'plan.json'),
             'replay_card_sha256': sha(card_path), 'episode_ids': list(coverage),
             'source_pages': pages, 'whole_chains': len(episodes), 'requests': len(cases),
             'input_bytes': total_bytes, 'max_output_tokens_each': manifest['max_output_tokens_each'],
             'max_output_tokens_total': manifest['sum_reserved_output_tokens'], 'requests_sent': 0,
             'scope_frozen': True, 'whole_episode_required': True}
    write(replay_dir / 'review_scope.json', scope)
    return scope


def replay(operation, output, model=MODEL):
    from transformers import AutoTokenizer

    operation, output, model = (path.resolve() for path in (operation, output, model))
    if output.exists() or output.parent != operation:
        raise ValueError('replay needs a new destination in the closed collection')
    tokenizer = AutoTokenizer.from_pretrained(model, local_files_only=True)
    episodes, candidates, decisions = [], [], []
    for episode in actor_episodes(operation):
        counts = Counter()
        longest = 0
        for turn in episode_turns(tokenizer, episode):
            counts[turn['runtime_outcome']] += 1
            longest = max(longest, len(turn['input_ids']))
            decisions.append({**{k: v for k, v in turn.items()
                                 if k not in ('input_ids', 'attention_mask', 'loss_mask', 'position_ids')},
                              'sequence_tokens': len(turn['input_ids']),
                              'eligible_for_export': episode['program_success'] and turn['supervised_tokens'] > 0})
        episode.update(turn_counts={k: counts[k] for k in OUTCOME_COUNTS}, max_sequence_tokens=longest)
        episodes.append(episode)
        if episode['program_success'] and counts['runtime_accepted']:
            candidates.append(episode)

    with TemporaryDirectory(dir=operation) as temp:
        staged = Path(temp) / output.name
        staged.mkdir()
        decisions_path = staged / 'decisions.jsonl'
        write_jsonl(decisions_path, decisions)
        card_path = staged / 'replay_card.json'
        protocol = read(operation / 'manifest.json')['protocol']
        counts_by_split = {split: {outcome: sum(e['turn_counts'][outcome] for e in candidates if e['split'] == split)
                                  for outcome in OUTCOME_COUNTS} for split in SPLITS}
        card = {'status': 'offline_replayed_pending_independent_review', 'protocol': protocol,
                'actor_operation': str(operation), 'tokenizer': str(model),
                'frozen_inputs': {str(p): sha(p) for p in (operation / 'manifest.json', operation / 'summary.json',
                    operation / 'OPERATION_CLOSED.json', DEV / 'manifest.json', DEV / 'summary.json',
                    Path(__file__), Path(correction_data.__file__), Path(data.__file__))} | tokenizer_sources(model),
                'dev_baseline': str(DEV), 'episodes': episodes,
                'candidates_by_split': {s: [e['episode_id'] for e in candidates if e['split'] == s] for s in SPLITS},
                'candidate_turn_counts_by_split': counts_by_split,
                'decisions_sha256': sha(decisions_path), 'prompt_tokens_supervised': 0,
                'rejected_response_tokens_supervised': 0, 'truncation': False}
        write(card_path, card)
        staged.rename(output)
    return {'candidates': {s: len(ids) for s, ids in card['candidates_by_split'].items()},
            'replayed_turns': len(decisions)}


def freeze_dataset(replay_dir, output):
    from transformers import AutoTokenizer

    replay_dir, output = replay_dir.resolve(), output.resolve()
    if output.exists() or output.parent != replay_dir.parent:
        raise ValueError('use a new dataset directory inside the collection')
    card_path = replay_dir / 'replay_card.json'
    card, scope = read(card_path), read(replay_dir / 'review_scope.json')
    verify_files(card['frozen_inputs'])
    review = Path(scope['review_execution'])
    manifest, plan = check(review)
    if (scope['replay_card_sha256'] != sha(card_path) or scope['review_manifest_sha256'] != sha(review / 'manifest.json')
            or scope['review_plan_sha256'] != sha(review / 'plan.json')
            or card['decisions_sha256'] != sha(replay_dir / 'decisions.jsonl')
            or scope['review_operation_id'] != manifest['operation_id']):
        raise ValueError('review scope or replay data changed')

    closure_path, semantics_path = review / 'OPERATION_CLOSED.json', review / 'semantic_review.json'
    if not closure_path.is_file():
        raise ValueError('complete independent review required before dataset freeze')
    if not semantics_path.exists():
        adjudicate(review)
    evaluation_path = review / 'evaluation.json'
    semantics, evaluation = read(semantics_path), read(evaluation_path)
    if (evaluation['semantic_review_sha256'] != sha(semantics_path)
            or semantics.get('reviewer_independent') is not True
            or semantics['operation_manifest_sha256'] != plan['operation_manifest_sha256']
            or semantics['review_manifest_sha256'] != sha(review / 'manifest.json')
            or semantics['review_report_sha256'] != sha(review / 'report.json')):
        raise ValueError('dataset requires complete independent adjudication bound to the frozen review')
    verdicts = {e['run_id']: e for e in semantics['episodes']}
    expected = {i for ids in card['candidates_by_split'].values() for i in ids}
    if set(verdicts) != expected or len(verdicts) != len(semantics['episodes']):
        raise ValueError('independent review does not cover exactly the replay candidates')
    tokenizer = AutoTokenizer.from_pretrained(card['tokenizer'], local_files_only=True)
    rows = {s: [] for s in SPLITS}
    admitted = {s: [] for s in SPLITS}
    for episode in card['episodes']:
        run_id, split = episode['episode_id'], episode['split']
        if run_id not in expected:
            continue
        verdict = verdicts[run_id]
        if (verdict['whole_episode_reviewed'] is not True
                or any(verdict[key] != episode[key] for key in ('task_id', 'audit_sha256', 'result_sha256'))):
            raise ValueError(f'independent review is not bound to the whole original episode: {run_id}')
        if verdict['accepted'] is True:
            selected = [turn for turn in episode_turns(tokenizer, episode) if turn['supervised_tokens'] > 0]
            if len(selected) != episode['turn_counts']['runtime_accepted'] or not selected:
                raise ValueError(f'replay has changed after review: {run_id}')
            rows[split].extend(selected)
            admitted[split].append(run_id)
    if any(not admitted[s] for s in SPLITS):
        raise ValueError('both training and validation need independently accepted whole episodes')

    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / output.name
        staged.mkdir()
        token_files = {}
        for split in SPLITS:
            path = staged / (split + '.tokens.jsonl')
            write_jsonl(path, rows[split])
            token_files[path.name] = sha(path)
        result = {'status': 'accepted_native_token_data', 'protocol': card['protocol'],
                  'optimizer_role': 'coordinator', 'expert_weights_unchanged': True,
                  'episodes_by_split': {s: len(admitted[s]) for s in SPLITS}, 'admitted_episode_ids': admitted,
                  'rows_by_split': {s: len(rows[s]) for s in SPLITS}, 'token_files_sha256': token_files,
                  'tokenizer_files_sha256': tokenizer_sources(Path(card['tokenizer'])),
                  'source_replay': str(replay_dir), 'source_card_sha256': sha(card_path),
                  'review_scope_sha256': sha(replay_dir / 'review_scope.json'),
                  'review_operation_id': scope['review_operation_id'], 'review_sha256': sha(semantics_path),
                  'dev_baseline': card['dev_baseline'], 'prompt_tokens_supervised': 0,
                  'rejected_response_tokens_supervised': 0, 'truncation': False, 'formal_training_activated': False}
        write(staged / 'token_data_card.json', result)
        staged.rename(output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    offline = modes.add_parser('replay')
    offline.add_argument('operation', type=Path)
    offline.add_argument('output', type=Path)
    offline.add_argument('--model', type=Path, default=MODEL)
    scope = modes.add_parser('freeze-review')
    scope.add_argument('replay_dir', type=Path)
    dataset = modes.add_parser('freeze-dataset')
    dataset.add_argument('replay_dir', type=Path)
    dataset.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.mode == 'replay':
        result = replay(args.operation, args.output, args.model)
    elif args.mode == 'freeze-review':
        result = freeze_review_scope(args.replay_dir)
    else:
        result = freeze_dataset(args.replay_dir, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
