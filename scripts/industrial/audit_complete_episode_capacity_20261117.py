"""Audit retained complete training episodes offline, never call a model or HTTP."""
import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from industrial_agent.api_sizing import input_bytes
from industrial_agent.expert_context import intern_messages, restore_messages, semantic_messages

BASE = ROOT / 'artifacts/industrial/normal_primary_20261117'
EXPECTED_LOGS = {'coordinator.api.jsonl', 'monitoring.api.jsonl',
                 'knowledge.api.jsonl', 'workorder.api.jsonl'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(out):
    out.mkdir(exist_ok=False)
    data = BASE.parent / 'execution_20261116/final_candidate/conservative_train_view.jsonl'
    rows = [json.loads(line) for line in data.read_text().splitlines()]
    selection = BASE / 'training_match_audit.json'
    selected = json.loads(selection.read_text())['restore_episodes']
    sources = {str(p.resolve()): sha(p) for p in (data, selection, Path(__file__),
               ROOT / 'src/industrial_agent/expert_context.py',
               ROOT / 'src/industrial_agent/api_sizing.py')}
    results, unavailable = [], []
    for entry in selected:
        episode = entry['episode_id']
        row = next(r for r in rows if r['episode_id'] == episode)
        path = Path(row['source_trace'])
        logs = list(path.parent.glob('*.api.jsonl')) if path.is_file() else []
        if not EXPECTED_LOGS.issubset({p.name for p in logs}):
            unavailable.append({'episode_id': episode,
                                'reason': 'four_role_logs_not_at_registered_path'})
            continue
        sources[str(path)] = sha(path)
        trace = [json.loads(line) for line in path.read_text().splitlines()]
        requests = []
        for log in sorted(logs):
            if log.name not in EXPECTED_LOGS:
                continue
            sources[str(log)] = sha(log)
            for line, event in enumerate(map(json.loads, log.read_text().splitlines()), 1):
                if event.get('kind') != 'request' or 'payload' not in event:
                    continue
                body = copy.deepcopy(event['payload'])
                expert = log.name != 'coordinator.api.jsonl'
                original = body['messages']
                # Saved expert payloads may already contain the old wire codec.
                # Restore first, so this is not an unrealistic second encoding.
                decoded = restore_messages(original) if expert else original
                wire, stats = intern_messages(decoded) if expert else (decoded, {'codec_applied': False})
                assert semantic_messages(restore_messages(wire)) == semantic_messages(decoded)
                assert [m for m in wire if m['role'] == 'assistant'] == [
                    m for m in decoded if m['role'] == 'assistant']
                candidate = copy.deepcopy(body)
                candidate.update(messages=wire, model='glm-5.3-flash' if expert else 'glm-5.3',
                                 max_tokens=16384 if expert else 4096,
                                 reasoning_effort='max' if expert else 'low',
                                 thinking={'type': 'enabled'})
                before, after = input_bytes(original, body), input_bytes(wire, candidate)
                requests.append({'role': log.name.removesuffix('.api.jsonl'),
                                 'log_line_1based': line, 'original_bytes': before,
                                 'candidate_bytes': after, 'exceeds_96000': after > 96000,
                                 'request_id': event.get('reservation_id'),
                                 'codec_applied': stats['codec_applied']})
        assert requests, episode
        results.append({'episode_id': episode, 'trace_sha256': sha(path),
                        'training_decisions': entry['rows'], 'all_registered_roles_found': True,
                        'requests': requests, 'n': len(requests),
                        'max_candidate_bytes': max(r['candidate_bytes'] for r in requests),
                        'over_96000': sum(r['exceeds_96000'] for r in requests),
                        'terminal_finish_actions': sum(e['kind'] == 'coordinator_action' and
                            e.get('action', {}).get('action') == 'finish' for e in trace)})
    assert len(results) == 4, 'Do not silently change the predeclared historical audit population'
    flat = [r for e in results for r in e['requests']]
    report = {
        'status': 'observed_complete_episode_capacity_audited', 'episodes': results,
        'unavailable_or_legacy': unavailable, 'request_count': len(flat),
        'max_candidate_bytes': max(r['candidate_bytes'] for r in flat),
        'over_96000': sum(r['exceeds_96000'] for r in flat),
        'per_role': {role: {'requests': sum(r['role'] == role for r in flat),
                          'max_bytes': max(r['candidate_bytes'] for r in flat if r['role'] == role),
                          'over_96000': sum(r['exceeds_96000'] for r in flat if r['role'] == role)}
                     for role in sorted({r['role'] for r in flat})},
        'scope': 'Four complete training-shared recovery examples with explicit recipes; '
                 'historical inputs and schemas. Replay sizes, not a fresh normal open-goal workflow.',
        'candidate_body_normalization': 'Restore old expert codec then apply current lossless codec '
                 'once. Coordinator input unchanged (runtime does not intern coordinator messages). '
                 'Metadata model and max_tokens4096/16384, effortlow/max normalized. '
                 'Historical schema/state retained; current presentation changes not simulated.',
        'no_capacity_guarantee_for_unobserved_future_requests': True,
        'old_data_or_scores_changed': False, 'new_external_or_model_calls': 0,
        'source_files': sources,
    }
    with (out / 'report.json').open('x') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({k: v for k, v in report.items() if k not in
                      {'episodes', 'source_files', 'unavailable_or_legacy'}}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    audit(parser.parse_args().out.resolve())
