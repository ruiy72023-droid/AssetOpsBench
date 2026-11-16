"""Expose exact counts/full source rows for the three disputed sampling blocks.

Creates review inputs only. Requires a real completed teacher handoff at the
current query limit; never substitutes an engineering script or rewrites data.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def rows(path):
    return list(map(json.loads, Path(path).read_text().splitlines()))


def prepare(export, output):
    manifest_path = export / 'manifest.json'
    manifest = read(manifest_path)
    data_path = export / 'train_candidate.jsonl'
    assert sha(data_path) == manifest['data_sha256']
    source = ROOT / 'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    historical = rows(source)
    prior_path = B / 'sampling_independent_review_v1_20261114/report.json'
    prior = read(prior_path)
    judgments = {r['row']: r for item in prior['results'] if item['judgment']
                 for r in item['judgment']['rows'] if r['row'] >= 0}
    disputed = {i for i, r in judgments.items() if r['verdict'] != 'acceptable'}
    assert disputed == {0, 14, 27}
    packet_path = B / 'sampling_review_packet_v1_20261114/review_inputs_not_training.jsonl'
    old_packets = rows(packet_path)
    selected_path = B / 'repetition_analysis_v4/representative_candidate.jsonl'
    kept = {r['sample_hash'] for r in rows(selected_path)}
    demo = None
    for row in rows(data_path):
        state = json.loads(row['messages'][-1]['content'])
        action = json.loads(row['completion'])
        if (state.get('verification_query_limit') == 4 and action['action'] == 'handoff'
                and max(state.get('verification_query_counts', {}).values(), default=0) == 4):
            assert any(e['run_id'] == row['episode_id'] for e in manifest['episodes'])
            demo = row
            break
    assert demo, 'Need a real complete current query4 teacher episode, not a scripted substitute'
    output.mkdir(parents=True, exist_ok=False)
    packets = []
    for prior_id in sorted(disputed):
        original = old_packets[prior_id]
        facts = json.loads(original['messages'][0]['content'])
        actual = []
        for i in facts['rows_1based']:
            row = historical[i - 1]
            state = json.loads(row['messages'][-1]['content'])
            action = json.loads(row['completion'])
            oid = action['operation_id']
            actual.append({'row_1based': i, 'query_count': state['verification_query_counts'].get(oid),
                           'query_limit': state['verification_query_limit'],
                           'selected': row['sample_hash'] in kept, 'complete_original_row': row})
        facts['count_values_in_actual_rows'] = [item['query_count'] for item in actual]
        facts['omitted_rows_1based'] = [item['row_1based'] for item in actual if not item['selected']]
        facts['count_range_interpretation'] = 'Min/max only; no intermediate rows or counts are implied. Only rows_1based actually occur in this recurrence block.'
        facts['full_original_rows'] = actual
        facts['previous_independent_judgment'] = judgments[prior_id]
        facts['previous_review_row'] = prior_id
        facts['separate_actual_query4_demonstration'] = demo
        facts['adjudication_scope'] = 'Assess the original sampling proposal against these exact source facts. Preserve the previous judgment as history. Do not assume that historical query32 became query4. The separate current example still needs its own ordinary semantic admission.'
        packets.append({'messages': [{'role': 'user', 'content': json.dumps(facts, ensure_ascii=False)}],
                        'completion': original['completion'], 'split': 'train',
                        'episode_id': 'sampling_adjudication_prior_' + str(prior_id),
                        'group': 'review_policy_only_not_training_data'})
    target = output / 'review_inputs_not_training.jsonl'
    target.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in packets))
    report = {'status': 'pending_focused_independent_adjudication', 'prior_rows': sorted(disputed),
              'prior_acceptable_rows_reused': sorted(set(judgments) - disputed),
              'current_demo_sample_hash': demo['sample_hash'], 'current_demo_episode': demo['episode_id'],
              'current_demo_requires_ordinary_semantic_admission': True,
              'review_inputs_sha256': sha(target), 'data_accepted': False,
              'frozen_files': {str(p.resolve()): sha(p) for p in [source, prior_path, packet_path,
                  selected_path, manifest_path, data_path, Path(__file__)]}}
    (output / 'manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'focused_blocks': len(packets), 'requests_sent': 0,
                      'current_demo_sample_hash': demo['sample_hash']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--export', dest='export_path', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.export_path.resolve(), args.output.resolve())
