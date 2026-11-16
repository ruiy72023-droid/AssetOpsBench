"""Issue an exact-file card only after explicit semantic and format decisions.

This registers evidence; it never creates a semantic acceptance or starts a run.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def issue(directory, decision_path):
    data = directory / 'train.jsonl'
    digest = sha(data)
    manifest = read(directory / 'manifest.json')
    coverage = read(directory / 'coverage_compatibility.json')
    official = read(directory / 'official_verl_audit.json')
    decision = read(decision_path)
    assert all(x['data_sha256'] == digest for x in [manifest, coverage, official, decision])
    assert decision['status'] == 'accepted'
    assert decision['coverage_sha256'] == sha(directory / 'coverage_compatibility.json')
    assert decision['scope'] == 'exact merged training data semantic and coverage decision only'
    assert decision['source_admission_status'] == 'accepted_complete_episodes_after_source_and_independent_review'
    assert decision['sampling_status'] == 'accepted_deterministic_sampling_before_dev42'
    assert decision['limitations'] and decision['coverage_resolution']
    for name, h in decision['frozen_files'].items():
        assert sha(name) == h, name
    for name, h in manifest['frozen_inputs'].items():
        assert sha(name) == h, name
    assert not coverage['group_leakage']
    assert not coverage['missing_conditions'], 'Missing independent conditions need an explicit revised coverage decision, not silent acceptance'
    assert official['model'] == 'Qwen/Qwen3-4B'
    assert official['model_revision'] == '3101254bbe4169895668a0e7653c3fd1f313576e'
    assert official['rows'] == coverage['training_rows'] == manifest['training_rows']
    assert official['output_reserve'] == 4096 and official['truncation'] is False
    assert official['prompt_and_action_mask_verified'] is True
    assert official['only_action_eos_and_official_newline_supervised'] is True
    assert official['max_prompt_length'] + official['output_reserve'] <= 49152
    assert sha(official['official_loader']) == official['official_loader_sha256']
    for name, h in official['tokenizer_files'].items():
        assert sha(name) == h, name
    assert sha(directory / 'canonical_all.jsonl') == manifest['canonical_sha256']
    assert sha(directory / 'evidence_index.jsonl') == manifest['evidence_index_sha256']
    assert sha(directory / 'deduplication_rows.jsonl') == manifest['deduplication_rows_sha256']
    files = {}
    def register(path, expected=None):
        path = Path(path).resolve()
        h = sha(path)
        assert expected is None or h == expected, str(path)
        assert str(path) not in files or files[str(path)] == h
        files[str(path)] = h
    for name, h in {**manifest['frozen_inputs'], **decision['frozen_files']}.items():
        register(name, h)
    for name in ['train.jsonl', 'canonical_all.jsonl', 'evidence_index.jsonl',
                 'compatibility_rows.jsonl', 'deduplication_rows.jsonl', 'manifest.json', 'coverage_compatibility.json',
                 'official_verl_audit.json']:
        register(directory / name)
    register(decision_path)
    register(Path(__file__))
    old_registry = ROOT / 'artifacts/industrial/final_candidate_v2_20261113/evidence_registry.json'
    for name, h in read(old_registry)['files'].items():
        register(name, h)
    register(old_registry)
    # New exports point to the immutable source bundles, not mutable live code.
    for name in list(files):
        path = Path(name)
        if path.name != 'manifest.json':
            continue
        value = read(path)
        if 'source_protocol' not in value:
            continue
        protocol_path = Path(value['source_protocol'])
        register(protocol_path, value['source_protocol_sha256'])
        protocol = read(protocol_path)
        register(protocol_path.parent / 'selection.json', protocol['selection_sha256'])
        for original, h in protocol['files'].items():
            register(protocol_path.parent / 'source_bundle' / Path(original).relative_to(ROOT), h)
        for case in protocol['cases']:
            case_path = protocol_path.parent / case['directory']
            register(case_path / 'plan.json', case['plan_sha256'])
            for candidate in ['verdict.json', 'summary.json', 'checkpoint/manifest.json']:
                if (case_path / candidate).is_file():
                    register(case_path / candidate)
            checkpoint = case_path / 'checkpoint'
            if (checkpoint / 'manifest.json').is_file():
                for part, h in read(checkpoint / 'manifest.json')['files'].items():
                    register(checkpoint / part, h)
    for line in (directory / 'evidence_index.jsonl').open():
        source = json.loads(line)['source']
        path = source.get('resolved_trace') or source.get('source_trace')
        assert path, 'Every admitted row needs its immutable source trace'
        register(path, source['source_trace_sha256'])
    failures = []
    for path in sorted(B.glob('teacher_*/report.json')):
        report = read(path)
        failed = [r['task_id'] for r in report.get('results', []) if not r.get('score', {}).get('success')]
        if report.get('stop') or failed:
            failures.append({'report': str(path.resolve()), 'report_sha256': sha(path),
                             'failed_tasks': failed, 'stop': report.get('stop'),
                             'failed_episode_fragments_admitted': False})
            register(path)
    registry = {'status': 'verified', 'data_sha256': digest, 'files': files,
                'failures': failures, 'row_index': 'evidence_index.jsonl',
                'historical_trace_lookup': 'Verified recovery manifest and resolved_trace; never recreate old mutable runs',
                'input_output_rewritten': False}
    write(directory / 'evidence_registry.json', registry)
    card = {'status': 'accepted_for_sft', 'scope': 'data acceptance only; formal training remains gated',
            'split': 'train', 'data_sha256': digest,
            'decisions': manifest['training_rows'], 'canonical_decisions': manifest['canonical_rows'],
            'historical_canonical_decisions': 1190, 'historical_selected_decisions': 938,
            'new_decisions': manifest['new_rows'], 'new_complete_episodes': manifest['new_episodes'],
            'verified_episode_count': len({json.loads(line)['episode_id'] for line in data.open()}),
            'groups': coverage['original_splits']['train'], 'missing_groups': [],
            'semantic_acceptance': {'path': str(decision_path), 'sha256': sha(decision_path)},
            'official_loader_audit': {'path': str(directory / 'official_verl_audit.json'),
                                      'sha256': sha(directory / 'official_verl_audit.json')},
            'source_evidence': {'path': str(directory / 'evidence_registry.json'),
                                'sha256': sha(directory / 'evidence_registry.json')},
            'training_readiness': 'Requires accepted frozen17 protocol, final4B technical evidence, current base dev42 and real formal gate',
            'dev42_started': False, 'test_started': False, 'formal_sft_activated': False,
            'limitations': decision['limitations']}
    write(directory / 'data_card.json', card)
    print(json.dumps({k: card[k] for k in ['status', 'decisions', 'canonical_decisions', 'data_sha256']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--decision', type=Path, required=True)
    args = parser.parse_args()
    issue(args.candidate.resolve(), args.decision.resolve())
