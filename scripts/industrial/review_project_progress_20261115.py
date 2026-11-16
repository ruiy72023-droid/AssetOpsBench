"""Read-only evidence recheck and bounded planning inputs; no model calls."""
import collections
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
OUT = B / 'project_progress_review_20261115'


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    assert not OUT.exists(), 'Preserve previous reviews; use a new version.'
    current = B / 'scope_v2_final_candidate_20261114'
    original = ROOT / 'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    prior = B / 'v21_revised_candidate_20261114/train.jsonl'
    data = current / 'train.jsonl'
    content = data.read_bytes()
    lines = content.splitlines(keepends=True)
    rows = [json.loads(line) for line in lines]
    card = read(current / 'data_card.json')
    registry = read(current / 'evidence_registry.json')
    verification = read(B / 'scope_v2_fee_waiver_20261114/final_verification_20261115.json')
    frozen = dict(registry['files'])
    for path, digest in verification['final_files'].items():
        assert path not in frozen or frozen[path] == digest
        frozen[path] = digest
    failures = []
    for path, expected in frozen.items():
        if not Path(path).is_file() or sha(path) != expected:
            failures.append(path)
    assert not failures, failures
    assert len(rows) == 1283 and sha(data) == card['data_sha256']
    assert content.startswith(original.read_bytes()) and content.startswith(prior.read_bytes())
    assert sha(original) == 'd5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'

    counts = collections.Counter(r['group'] for r in rows)
    episodes = {g: len({r['episode_id'] for r in rows if r['group'] == g}) for g in counts}
    statistics = read(B / 'nine_family_statistics_plan_20261115/report.json')
    assert all(counts[r['group']] == r['current_decisions'] and
               episodes[r['group']] == r['current_episodes'] for r in statistics['rows'])
    concerns = read(B / 'three_data_concerns_audit_20261115/report.json')
    verify = [r for r in rows if json.loads(r['completion'])['action'] == 'verify_operation']
    assert len(verify) == concerns['current']['verify_decisions'] == 401
    query4_exhausted = []
    for i, row in enumerate(rows, 1):
        state = json.loads(row['messages'][-1]['content'])
        if (json.loads(row['completion'])['action'] == 'handoff'
                and state.get('verification_query_limit') == 4
                and max(state.get('verification_query_counts', {}).values(), default=0) == 4):
            query4_exhausted.append(i)

    # A conservative proposal only: retain the three disputed blocks in full.
    packet = [json.loads(line) for line in (B / 'sampling_review_packet_v1_20261114/review_inputs_not_training.jsonl').read_text().splitlines()]
    review = read(B / 'sampling_independent_review_v1_20261114/report.json')
    verdicts = {r['row']: r['verdict'] for case in review['results']
                for r in (case.get('judgment') or {}).get('rows', []) if r['row'] >= 0}
    assert len(verdicts) == 32
    disputed = sorted(i for i, verdict in verdicts.items() if verdict != 'acceptable')
    assert disputed == [0, 14, 27]
    retained = set()
    for i in disputed:
        retained.update(json.loads(packet[i]['messages'][0]['content'])['rows_1based'])
    old_view = [json.loads(line) for line in (B / 'repetition_analysis_v4/representative_candidate.jsonl').read_text().splitlines()]
    kept = {row['sample_hash'] for row in old_view}
    extra = [i for i in sorted(retained) if rows[i - 1]['sample_hash'] not in kept]
    proposal_count = len(old_view) + len(extra) + len(rows) - 1190
    assert len(old_view) == 938 and extra == [488] and proposal_count == 1032

    historical17 = []
    for path in sorted((ROOT / 'artifacts/industrial').glob('common_budget_calibration*/budget_report.json')):
        doc = read(path)
        historical17.append({'path': str(path), 'sha256': sha(path), 'status': doc['status'],
                             'completed_cases': doc.get('completed_cases'),
                             'fixed_case_count': doc.get('fixed_case_count'),
                             'passed_cases': sum(bool(r.get('passed')) for r in doc.get('results', [])),
                             'protocol_sha256': doc.get('protocol_sha256'),
                             'current_protocol_acceptance_transfer': False})
    policy = read(B / 'split_scope_review_v2_20261114/report.json')
    matrix = {r['task_id']: r for r in read(B / 'scenarios_combined_v2_20261114/coverage_matrix.json')}
    proposed = ['diversity_train_10', 'diversity_train_16', 'diversity_train_17',
                'diversity_train_12', 'diversity_train_18']
    conditional = ['diversity_train_09', 'diversity_train_23', 'diversity_train_27']
    assert set(proposed + conditional) <= set(policy['allowed_task_ids'])
    assert not set(proposed + conditional) & set(card['demonstrated_expansion_conditions'])
    closure = read(B / 'scope_v2_fee_waiver_20261114/OPERATION_CLOSED.json')
    settlement = read(B / 'scope_v2_fee_waiver_20261114/teacher_settlement_audit.json')
    assert closure['inflight'] == settlement['inflight_calls'] == settlement['unknown_calls'] == 0
    assert closure['automatic_continuation'] is False
    assert not (ROOT / 'configs/industrial/verl_4b_formal_experiment.json').exists()
    output = {
        'status': 'local_evidence_recheck_passed_bounded_future_plan_only',
        'date': '2026-11-15', 'data_sha256': sha(data), 'original_sha256': sha(original),
        'decisions': len(rows), 'episodes': len({r['episode_id'] for r in rows}),
        'original1190_and_prior1195_byte_prefixes_preserved': True,
        'registered_files_rehashed': len(registry['files']), 'unique_files_rehashed_including_closing_records': len(frozen),
        'hash_failures': failures,
        'family_counts': [{'group': r['group'], 'label': r['type_zh'], 'decisions': counts[r['group']],
                           'episodes': episodes[r['group']]} for r in statistics['rows']],
        'archive_semantics': '1283 archived and admitted decisions; no sampling activated; no SFT acceptance.',
        'sampling_proposal': {'status': 'not_activated_not_finally_accepted',
            'legacy_candidate_rows': 938, 'legacy_accepted_review_blocks': 29,
            'disputed_review_block_ids_retained_in_full': disputed,
            'additional_retained_original_row_indices': extra,
            'current_candidate_planned_rows_if_other_checks_pass': proposal_count,
            'all_new93_decisions_preserved': True, 'native_weighted_loss_change': False,
            'current_query4_exhaustion_handoff_rows': query4_exhausted,
            'claim': 'Historical query32 recurrence selection only; not proof of current query4 exhaustion behavior.'},
        'historical17_reports': historical17,
        'current17': {'defined': 17, 'same_current_protocol_complete_measurements': 0,
                      'teacher_17_of_17_quality_success_is_not_a_gate': True},
        'proposed_first_wave': [matrix[k] for k in proposed],
        'conditional_second_wave_not_automatic': [matrix[k] for k in conditional],
        'planning_targets': '6 mismatch episodes is minimum illustrative coverage; 30-60 and nine-family ranges remain nonbinding future estimates, not proven sufficiency or current quotas.',
        'approval': 'No new private-data egress or APIs executed; prior nine-case operation is closed.',
        'formal_entry': {'production_pointer_exists': False,
            'legacy_freezer_hardcodes1190_and_requires_base_dev42': True,
            'pre_dev42_readiness_must_be_separate_from_post_dev42_sft_acceptance': True},
        'limitations': ['No GPU numeric probes rerun; prior numeric evidence applicability is limited to identical math/configuration.',
                       'Statistical independence and stable recognition are not established by episode counts.',
                       'Query4 exhaustion demonstration remains absent; do not create it merely to justify historical query32 reweighting.'],
        'new_model_requests': 0, 'training_or_evaluation_started_by_this_review': False,
        'stop_boundary': 'Before starting dev42 untrained base evaluation; no test, SFT or formal pointer activation.',
        'source_hashes': {str(p): sha(p) for p in [Path(__file__), original, prior, data,
            current / 'data_card.json', current / 'evidence_registry.json',
            B / 'split_scope_review_v2_20261114/policy.json',
            B / 'scenarios_combined_v2_20261114/coverage_matrix.json',
            B / 'nine_family_statistics_plan_20261115/report.json',
            B / 'three_data_concerns_audit_20261115/report.json']}}
    OUT.mkdir()
    (OUT / 'report.json').write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: output[k] for k in ['status', 'decisions', 'episodes', 'registered_files_rehashed',
                     'unique_files_rehashed_including_closing_records', 'hash_failures', 'new_model_requests']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
