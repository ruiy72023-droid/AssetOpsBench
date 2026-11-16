"""Freeze only after all seven finite batches have actual reviewed dispositions.

Preserve both baseline files byte for byte as prefixes. This does not activate
SFT, certify coverage sufficiency, execute the 17 cases, or infer new numerical
evidence from a data-file change.
"""
import collections
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_expansion_campaign_20261116 as campaign
import expansion_batch_review_20261116 as admission
import prepare_expansion_review_20261116 as first_source
import prepare_expansion_review_reuse_20261116 as later_source
from analyze_verification_diversity_20261113 import decision_state, fingerprint

BASE = campaign.B / 'v21_final_candidate_20261115'
OUT = campaign.OUT.parent / 'final_candidate'


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def census(items):
    return {family: {'rows': sum(r['group'] == family for r in items),
                     'episodes': len({r['episode_id'] for r in items if r['group'] == family})}
            for family in sorted({r['group'] for r in items})}


def repeated_verification_blocks(items):
    """Candidates only; changed transcripts or business state split a block."""
    blocks = []
    current = []
    previous = None
    def finish():
        if len(current) > 1:
            blocks.append({'rows_1based': list(current),
                           'representatives_1based': sorted({current[0], current[len(current)//2], current[-1]}),
                           'decision': 'retain_all_new_rows_without_an_additional_frequency_decision',
                           'key_state_transitions_preserved': True})
    for i, row in enumerate(items, 1):
        state, action, oid = decision_state(row)
        if action['action'] != 'verify_operation':
            finish(); current = []; previous = None
            continue
        count = state.get('verification_query_counts', {}).get(oid)
        limit = state.get('verification_query_limit')
        if type(count) is int and type(limit) is int:
            state['verification_query_counts'].pop(oid)
            state['target_verification_count_phase'] = ('initial' if count == 0 else 'early' if count <= 2
                else 'below_limit' if count < limit else 'at_limit' if count == limit else 'over_limit')
        visible = json.loads(row['messages'][-1]['content'])
        signature = fingerprint({'episode': row['episode_id'], 'state': state,
            'visible_transcript': visible.get('messages'), 'actor_prompts': row['messages'][:-1],
            'action': {k: v for k, v in action.items() if k not in ['state_version', 'instruction']}})
        if signature != previous:
            finish(); current = []
        current.append(i); previous = signature
    finish()
    return blocks


def freeze():
    manifest = campaign.check()
    assert not OUT.exists(), 'Never overwrite a frozen final candidate'
    assert len(manifest['cases']) == 35
    if any(not (campaign.OUT / ('batch_%02d' % batch) / 'review_and_coverage_closed.json').is_file()
           for batch in range(1, 8)):
        raise ValueError('All seven batches need actual source, review and coverage closure before freezing')
    registry = campaign.read(BASE / 'evidence_registry.json')
    for path, digest in registry['files'].items():
        assert campaign.sha(path) == digest, path
    original = (BASE / 'train.jsonl').read_bytes()
    viewbytes = (BASE / 'conservative_train_view.jsonl').read_bytes()
    existing = rows(BASE / 'train.jsonl')
    oldview = rows(BASE / 'conservative_train_view.jsonl')
    mapping = rows(BASE / 'row_decisions.jsonl')
    index = rows(BASE / 'evidence_index.jsonl')
    assert len(existing) == len(mapping) == len(index) == 1300 and len(oldview) == 1049
    assert sum(r['decision'] == 'exclude_from_view_only' for r in mapping) == 251
    additions = []
    episodes = []
    held = []
    provenance = []
    frozen = {str(Path(__file__).resolve()): campaign.sha(Path(__file__))}
    reviewed_batches = []
    for batch in range(1, 8):
        admission.source = first_source if batch == 1 else later_source
        directory, review = admission.configure(batch)
        closed = campaign.read(directory / 'review_and_coverage_closed.json')
        eligible_path = directory / 'eligible_new_rows.jsonl'
        assert closed['source_review_complete'] and closed['eligible_rows_sha256'] == campaign.sha(eligible_path)
        source = admission.source.OUT
        plan = campaign.read(admission.reviewer.SOURCE)
        assert campaign.sha(admission.reviewer.SOURCE) == closed['review_source_plan_sha256']
        for path, digest in plan['source_files'].items():
            assert campaign.sha(path) == digest, path
            frozen[path] = digest
        if plan['cases']:
            rm = campaign.read(review / 'manifest.json')
            for path, digest in rm['files'].items():
                assert campaign.sha(path) == digest, path
                frozen[path] = digest
            report = campaign.read(review / 'report.json')
            assert report['stop'] is None and len(report['results']) == len(plan['cases'])
            checked = admission.audit_review_receipts(review, report)
            assert checked == closed['review_receipt_crosschecks']
            decisions = admission.episode_decisions(plan, report['results'])
            judgments = {j['row']: j for result in report['results'] for j in result['judgment']['rows'] if j['row'] >= 0}
        else:
            decisions = admission.episode_decisions(plan, [])
            judgments = {}
        assert decisions == closed['episode_dispositions']
        allowed = {i for d in decisions if d['eligible_for_final_archive'] for i in d['rows_0based']}
        raw = (source / 'train_candidate_not_admitted.jsonl').read_bytes().splitlines(keepends=True)
        assert eligible_path.read_bytes() == b''.join(raw[i] for i in sorted(allowed))
        src = rows(source / 'row_sources.jsonl')
        teacher_report = campaign.read(directory / 'report.json')
        for entry in [c for c in manifest['cases'] if c['batch'] == batch]:
            case = Path(entry['directory'])
            assert campaign.read(case / 'verdict.json') == next(r for r in teacher_report['results'] if r['task_id'] == entry['task_id'])
            for path in case.glob('*.json'):
                frozen[str(path)] = campaign.sha(path)
            checkpoint = case / 'checkpoint'
            cm = campaign.read(checkpoint / 'manifest.json')
            frozen[str(checkpoint / 'manifest.json')] = campaign.sha(checkpoint / 'manifest.json')
            for name, digest in cm['files'].items():
                assert campaign.sha(checkpoint / name) == digest, name
                frozen[str(checkpoint / name)] = digest
        for i in sorted(allowed):
            row = json.loads(raw[i])
            assert hashlib.sha256(json.dumps([row['messages'], row['completion']], ensure_ascii=False, sort_keys=True).encode()).hexdigest() == row['sample_hash'] == src[i]['sample_hash']
            c = len(existing) + len(additions) + 1
            v = len(oldview) + len(additions) + 1
            additions.append(raw[i])
            provenance.append({**src[i], 'batch': batch, 'raw_judgment': judgments[i], 'input_output_modified': False})
            evidence = {'canonical_row_1based': c, 'sample_hash': row['sample_hash'],
                        'origin': 'expansion_campaign_20261116', 'source': provenance[-1], 'input_output_modified': False}
            index.append(evidence)
            mapping.append({'canonical_row_1based': c, 'view_row_1based': v, 'decision': 'retain',
                'reason': 'complete_source_audited_independently_reviewed_episode_new_rows_preserved',
                'sample_hash': row['sample_hash'], 'canonical_line_sha256': hashlib.sha256(raw[i]).hexdigest(),
                'episode_id': row['episode_id'], 'family': row['group'],
                'action': json.loads(row['completion'])['action'], 'source_mapping': evidence})
        episodes.extend(d for d in decisions if d['eligible_for_final_archive'])
        held.extend(plan['held_episodes'])
        held.extend(d for d in decisions if not d['eligible_for_final_archive'])
        reviewed_batches.append(closed)
        for path in [directory / 'review_and_coverage_closed.json', directory / 'episode_review_dispositions.json', eligible_path]:
            frozen[str(path)] = campaign.sha(path)
    added_rows = [json.loads(line) for line in additions]
    candidate = existing + added_rows
    view = oldview + added_rows
    repeated = repeated_verification_blocks(added_rows)
    counts = collections.Counter(r['sample_hash'] for r in candidate)
    duplicate_hashes = {k: v for k, v in counts.items() if v > 1}
    OUT.mkdir()
    (OUT / 'train.jsonl').write_bytes(original + b''.join(additions))
    (OUT / 'conservative_train_view.jsonl').write_bytes(viewbytes + b''.join(additions))
    def jsonl(name, values):
        with (OUT / name).open('x') as stream:
            for value in values:
                stream.write(json.dumps(value, ensure_ascii=False) + '\n')
    jsonl('evidence_index.jsonl', index)
    jsonl('row_decisions.jsonl', mapping)
    jsonl('new_review_sources.jsonl', provenance)
    admission.write_once(OUT / 'sampling_decision.json', {
        'old_251_exclusions_preserved': True, 'disputed_historical_blocks_retained': [0, 14, 27],
        'new_repetition_blocks': repeated, 'new_exact_content_duplicate_hashes': duplicate_hashes,
        'new_rows_all_preserved': True, 'archive_complete_admitted_source_episodes': True,
        'reason': 'Do not inherit old block equivalence for new rows. Preserve all new decisions; recurrence alone does not prove removability.',
        'no_weighted_loss_activated': True, 'mapping_sha256': campaign.sha(OUT / 'row_decisions.jsonl')})
    initial = campaign.read(campaign.OUT / 'coverage_start.json')['all60']
    new_tasks = {e['task_id'] for e in episodes}
    covered = {r['task_id'] for r in initial if r['condition_has_admitted_episode']} | new_tasks
    missing = [r['task_id'] for r in initial if r['new_v2_eligible'] and r['task_id'] not in covered]
    card = {'status': 'finite_expansion_frozen_pending_exact_file_and_current_protocol_checks',
        'canonical': {'path': str(OUT / 'train.jsonl'), 'sha256': campaign.sha(OUT / 'train.jsonl'),
                      'rows': len(candidate), 'episodes': len({r['episode_id'] for r in candidate})},
        'offline_training_view': {'path': str(OUT / 'conservative_train_view.jsonl'),
            'sha256': campaign.sha(OUT / 'conservative_train_view.jsonl'), 'rows': len(view),
            'episodes': len({r['episode_id'] for r in view}), 'formally_activated': False},
        'new_rows': len(additions), 'new_episodes': len(episodes), 'archive_family_distribution': census(candidate),
        'view_family_distribution': census(view), 'eligible_condition_count': 54, 'quarantined_condition_count': 6,
        'demonstrated_condition_count': len(covered), 'missing_conditions': missing,
        'held_new_episodes': held, 'bounded_campaign_is_not_long_term_coverage_acceptance': True,
        'remaining_explicit_gaps': campaign.read(campaign.OUT / 'coverage_start.json')['first_priority_gaps'],
        'evaluation_limit': 'Original dev42/test42 instances excluded; definitions inspected and mechanisms shared. No unseen-mechanism claim.',
        'legacy_semantic_objections_preserved': campaign.read(BASE / 'data_card.json')['legacy_review_objections'],
        'campaign_usage': {
            'teacher_requests': sum(b['api_calls'] for batch in reviewed_batches for b in batch['teacher_actual_usage'].values()),
            'teacher_actual_tokens': sum(b['tokens'] for batch in reviewed_batches for b in batch['teacher_actual_usage'].values()),
            'review_requests': sum(len(batch['review_receipt_crosschecks']) for batch in reviewed_batches),
            'review_actual_tokens': sum(batch['review_actual_tokens'] for batch in reviewed_batches),
            'failed_episodes_included_in_usage': True, 'platform_currency_bill_verified': False},
        'format_audits_passed': False, 'loader_new_process_resume_passed': False,
        'uniform17_executed': False, 'accepted_for_sft': False, 'dev42_started': False, 'test_started': False, 'sft_started': False}
    admission.write_once(OUT / 'data_card.json', card)
    for path in OUT.iterdir():
        if path.is_file():
            frozen[str(path)] = campaign.sha(path)
    admission.write_once(OUT / 'evidence_registry.json', {'files': frozen,
        'frozen_training_input_sha256': card['offline_training_view']['sha256'],
        'archive_sha256': card['canonical']['sha256'], 'formal_training_started': False})
    return {'archive_rows': len(candidate), 'view_rows': len(view), 'new_episodes': len(episodes),
            'missing_conditions': missing, 'new_repetition_blocks': len(repeated), 'accepted_for_sft': False}


if __name__ == '__main__':
    print(json.dumps(freeze(), ensure_ascii=False), flush=True)
