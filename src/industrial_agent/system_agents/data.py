"""Whole-episode admission and exact native-tool SFT records; no label repair."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normalize_reasoning(value):
    value = value.strip()
    if value.startswith('<think>'):
        value = value[len('<think>'):].lstrip('\n')
    if value.endswith('</think>'):
        value = value[:-len('</think>')].rstrip('\n')
    return value


def export_accepted(operation, review_path, output):
    operation, review_path, output = Path(operation), Path(review_path), Path(output)
    review = json.loads(review_path.read_text())
    if review.get('operation_manifest_sha256') != sha(operation / 'manifest.json'):
        raise ValueError('semantic review is not bound to this operation')
    if review.get('reviewer_independent') is not True:
        raise ValueError('independent whole-episode semantic review required')
    verdicts = {r['run_id']: r for r in review['episodes']}
    manifest = json.loads((operation / 'manifest.json').read_text())
    protocols = {json.loads((Path(item['path']) / 'plan.json').read_text()).get('protocol') for item in manifest['cases']}
    if len(protocols) != 1 or None in protocols:
        raise ValueError('missing or mixed actor protocols cannot share a training snapshot')
    if manifest.get('coordinator') not in {'teacher', 'local'}:
        raise ValueError('scripted engineering operations are never training demonstrations')
    rows, excluded = [], []
    for item in manifest['cases']:
        case = Path(item['path']);plan = json.loads((case / 'plan.json').read_text())
        run_id = plan['run_id'];verdict = verdicts.get(run_id, {})
        if plan['private']['split'] not in {'train', 'validation'}:
            excluded.append({'run_id': run_id, 'reason': 'evaluation_split_never_training'});continue
        score_path = case / 'result.json'
        if not score_path.exists() or not json.loads(score_path.read_text()).get('success'):
            excluded.append({'run_id': run_id, 'reason': 'no_complete_program_success'});continue
        if (verdict.get('accepted') is not True or verdict.get('result_sha256') != sha(score_path)
                or verdict.get('whole_episode_reviewed') is not True):
            excluded.append({'run_id': run_id, 'reason': 'whole_episode_semantics_not_accepted'});continue
        audit = case / 'system_agent_audit.jsonl'
        if verdict.get('audit_sha256') != sha(audit):
            raise ValueError('accepted source audit changed: ' + run_id)
        entries = [json.loads(s) for s in audit.read_text().splitlines()]
        responses = {e['call_id']: e for e in entries if e['kind'] == 'model_response'}
        requests = [e for e in entries if e['kind'] == 'model_request' and e['request']['role'] == 'coordinator']
        if any(e['id'] not in responses for e in requests):
            raise ValueError('orphan coordinator request in admitted episode')
        episode_rows = []
        for number, event in enumerate(requests):
            request = event['request'];response = responses[event['id']]['response']
            if request['model'].startswith('SCRIPTED'):
                raise ValueError('scripted model output cannot enter training')
            assistant = {k: response[k] for k in ('content', 'tool_calls') if k in response}
            assistant['role'] = 'assistant'
            if response.get('reasoning_content'):
                assistant['reasoning_content'] = normalize_reasoning(response['reasoning_content'])
            if not assistant.get('tool_calls'):
                raise ValueError('non-tool coordinator decision needs explicit review, not relabeling')
            episode_rows.append({'episode_id': run_id, 'decision_index': number,
                'task_id': plan['public']['task_id'], 'split': plan['private']['split'],
                'condition_group': plan['private'].get('condition_group', plan['public']['task_id']),
                'messages': request['messages'], 'tools': request['tools'], 'assistant': assistant,
                'enable_thinking': True, 'audit_call_id': event['id'],
                'audit_sha256': sha(audit), 'result_sha256': sha(score_path)})
        rows.extend(episode_rows)
    if not rows:
        raise ValueError('no independently accepted complete training episodes; no empty accepted dataset published')
    output.mkdir(parents=True, exist_ok=False)
    data = output / 'decisions.jsonl'
    data.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
    card = {'status': 'accepted_whole_episodes_before_tokenization', 'rows': len(rows),
            'episodes': len({r['episode_id'] for r in rows}), 'data_sha256': sha(data),
            'review_sha256': sha(review_path), 'excluded': excluded,
            'protocol': next(iter(protocols)), 'expert_weights_unchanged': True,
            'formal_training_activated': False}
    (output / 'data_card.json').write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n')
    return card


def encode_native_decision(tokenizer, row, context_limit=32768):
    options = {'tools': row['tools'], 'tokenize': True, 'return_dict': False,
               'enable_thinking': row['enable_thinking']}
    prompt = tokenizer.apply_chat_template(row['messages'], add_generation_prompt=True, **options)
    full = tokenizer.apply_chat_template(row['messages'] + [row['assistant']], add_generation_prompt=False, **options)
    if not isinstance(prompt, list) or not isinstance(full, list) or full[:len(prompt)] != prompt:
        raise ValueError('official prompt/completion token prefix mismatch')
    if len(full) > context_limit:
        raise ValueError('native SFT sequence exceeds context; no truncation')
    if len(full) <= len(prompt):
        raise ValueError('empty supervised response')
    mask = [0] * len(prompt) + [1] * (len(full) - len(prompt))
    return {'input_ids': full, 'attention_mask': [1] * len(full), 'loss_mask': mask,
            'position_ids': list(range(len(full))), 'supervised_tokens': sum(mask)}
