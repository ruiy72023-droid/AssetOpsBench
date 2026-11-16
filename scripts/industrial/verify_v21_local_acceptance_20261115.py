"""Offline checks of issued V21 local artifacts; does not initialize runtime/models."""
import collections
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'artifacts/industrial/data_diversity_revision_20261113/v21_local_acceptance_20261115'


def read(p):
    return json.loads(Path(p).read_text())


def sha(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def verify():
    manifest = read(OUT / 'manifest.json')
    for p, h in manifest['files'].items():
        assert sha(OUT / p) == h, p
    scope = read(OUT / 'scope_freeze.json')
    sampling = read(OUT / 'sampling_decision.json')
    archive_path = Path(sampling['archive'])
    assert sha(archive_path) == sampling['archive_sha256']
    lines = archive_path.read_bytes().splitlines(keepends=True)
    data = [json.loads(line) for line in lines]
    mapping = [json.loads(line) for line in (OUT / 'row_decisions.jsonl').read_text().splitlines()]
    assert [m['canonical_row_1based'] for m in mapping] == list(range(1, 1284))
    kept = [m for m in mapping if m['decision'] == 'retain']
    assert [m['view_row_1based'] for m in kept] == list(range(1, 1033))
    assert Path(sampling['view']).read_bytes() == b''.join(lines[m['canonical_row_1based'] - 1] for m in kept)
    for m, r, line in zip(mapping, data, lines):
        assert m['sample_hash'] == r['sample_hash']
        assert m['canonical_line_sha256'] == hashlib.sha256(line).hexdigest()
        assert m['source_mapping']['canonical_row_1based'] == m['canonical_row_1based']
        assert m['source_mapping']['sample_hash'] == m['sample_hash']
        assert r['split'] == 'train'
        if m['canonical_row_1based'] > 1190 or m['action'] != 'verify_operation':
            assert m['decision'] == 'retain'
    assert len({m['episode_id'] for m in kept}) == 137
    assert len(scope['allowed_task_ids']) == 54 and len(scope['quarantined_task_ids']) == 6
    assert not set(scope['allowed_task_ids']) & set(scope['quarantined_task_ids'])
    assert sum(len(g) for g in scope['related_groups'].values()) == 60
    block_audits = read(OUT / 'sampling_block_audit.json')
    resource_proofs = []
    for b in block_audits:
        ids = b['rows_1based']
        if b['original_judgment']['verdict'] != 'acceptable':
            assert all(mapping[i - 1]['decision'] == 'retain' for i in ids)
        assert all(mapping[i - 1]['decision'] == 'retain' for i in b['representatives_1based'])
        # Query count is deliberately sampled by phase. Resource counters may
        # progress, but cannot silently cross a visible exhaustion boundary.
        phases = set(); ratios = collections.defaultdict(list)
        unknown = set()
        for i in ids:
            state = json.loads(data[i - 1]['messages'][-1]['content'])
            budget = state['budget']; limits = state['effective_budget_limits']; phase = {}
            unknown.add(budget.get('unknown_usage_calls'))
            for count_key, limit_key in [('active_wall_seconds', 'active_wall_seconds'),
                ('api_calls', 'api_calls'), ('tokens', 'input_plus_output_tokens'),
                ('coordinator_steps', 'coordinator_steps'), ('tool_calls', 'tool_calls')]:
                count, limit = budget.get(count_key), limits.get(limit_key)
                assert isinstance(count, (int, float)) and isinstance(limit, (int, float)) and limit > 0
                phase[count_key] = count >= limit
                ratios[count_key].append(count / limit)
            phases.add(json.dumps(phase, sort_keys=True))
        assert len(phases) == 1 and unknown == {0}
        resource_proofs.append({'review_block_id_0based': b['review_block_id_0based'],
            'same_resource_exhaustion_phase': True, 'unknown_usage_calls': 0,
            'resource_utilization_ranges': {k: [min(v), max(v)] for k, v in ratios.items()},
            'business_time_wait_queryability_and_result_preserved': b['identical_projected_business_evidence_approval_wait_time_queryability_result_state']})
    package = OUT / 'first_wave_package'; protocol = read(package / 'protocol.json')
    assert protocol['task_order'] == ['diversity_train_10', 'diversity_train_16', 'diversity_train_17', 'diversity_train_12', 'diversity_train_18']
    assert protocol['egress_authorized'] is False and protocol['requests_sent'] == 0
    for p, h in protocol['sources'].items():
        assert sha(p) == h, p
        src = Path(p)
        try:
            relative = src.relative_to(ROOT)
        except ValueError:
            relative = Path('external_readonly') / src.relative_to('/')
        assert sha(package / 'source_bundle' / relative) == h
    cases = [read(package / ('case_%02d.json' % i)) for i in range(1, 6)]
    assert [c['task_id'] for c in cases] == protocol['task_order']
    assert collections.Counter(c['condition'] for c in cases) == {'target_mismatch': 2, 'required_step_missing': 1, 'order_mismatch': 2}
    for c in cases:
        assert c['task_id'] in scope['allowed_task_ids']
        assert c['protocol_sha256'] == sha(package / 'protocol.json')
        assert c['expected_original_steps'] != c['replacement_steps']
        assert c['private_local_fixture_not_direct_egress']['requirements'] == {'no_writes': True}
    assert not (ROOT / 'configs/industrial/verl_4b_formal_experiment.json').exists()
    assert not list(package.rglob('authorization.json'))
    return {'status': 'passed_local_artifact_checks', 'row_mappings': len(mapping), 'retained': len(kept),
        'omitted_only_from_view': len(mapping) - len(kept), 'episodes_preserved': 137,
        'checked_resource_blocks': resource_proofs, 'prepared_cases': len(cases),
        'new_api_calls': 0, 'official_template_loader_check_claimed': False,
        'sources': {str(Path(__file__).resolve()): sha(__file__), str(OUT / 'manifest.json'): sha(OUT / 'manifest.json')}}


if __name__ == '__main__':
    report = verify()
    target = OUT / 'local_validation.json'
    with target.open('x') as f:
        f.write(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in {'sources', 'checked_resource_blocks'}}))
