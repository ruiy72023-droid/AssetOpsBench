"""Accept exact audited bytes; freeze a single-route specification, never invent stage acceptance."""
import os
import json
from pathlib import Path
import runpy
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from industrial_agent.training.experiment import sha

OUT = ROOT / 'artifacts/industrial/verl_single_route_20261109'
CANDIDATE = ROOT / 'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109'


def read(p):
    return json.loads(p.read_text())


def save(p, obj):
    if p.exists():raise ValueError('immutable file exists: '+str(p))
    raw=(json.dumps(obj, ensure_ascii=False, indent=2)+'\n').encode()
    tmp=p.with_name(p.name+'.staging')
    with tmp.open('xb') as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())
    try:os.replace(tmp,p)
    except OSError:
        if not p.exists() or p.read_bytes()!=raw:raise
    if p.read_bytes()!=raw:raise ValueError('freeze readback mismatch')


def main():
    runpy.run_path(str(ROOT / 'scripts/industrial/verify_v2_semantic_policy.py'))
    data = CANDIDATE / 'sft_data/train.jsonl'
    digest = sha(data)
    assert digest == 'f2204fb48499250980cea6bd3d9b0d67a4fa0791da8a5826714c7112a2e0e0da'
    audit = read(OUT / 'fresh_data_integrity/summary.json')
    assert audit['passed'] and not audit['issue_counts'] and audit['samples'] == 1257 and audit['episodes'] == 122
    assert audit['data_sha256'] == digest and audit['split_groups_disjoint'] and not audit['test_data_used_for_training']
    lines = data.read_bytes().splitlines(keepends=True)
    source = ROOT / 'artifacts/industrial/shared_teacher_v4_20261105/sft_data/train.jsonl'
    parent = ROOT / 'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105/sft_data/train.jsonl'
    assert sha(source) == '42985cf57f680b6542d57fd890aa28d7a2ccf2bff35905445ffae9db049ea41b'
    assert sha(parent) == 'de064ce4cf40955b6dd8bc924f8a38a1c088aef8527e05fd30048527091304af'
    origin = source.read_bytes().splitlines(keepends=True)
    mappings = read(CANDIDATE / 'row_provenance_and_exclusions.json')
    excluded = []
    for row in mappings:
        assert __import__('hashlib').sha256(origin[row['source_row_0based']]).hexdigest() == row['source_line_bytes_sha256']
        if row['disposition'] == 'retained':
            assert lines[row['candidate_row_0based']] == origin[row['source_row_0based']]
        else:
            excluded.append(row)
    assert len(excluded) == 97
    assert data.read_bytes() == b''.join(x for i, x in enumerate(parent.read_bytes().splitlines(keepends=True)) if i != 803)
    tokens = read(CANDIDATE / 'cross_environment_token_mask_equality.json')
    assert tokens['status'] == 'passed' and tokens['candidate_data_sha256'] == digest and tokens['rows'] == 1257
    assert not tokens['mismatch_rows'] and not tokens['retained_parent_token_mask_mismatch_rows']
    context = read(CANDIDATE / 'context_49k.json')
    assert context['overflow_count'] == 0 and context['truncation'] is False
    # Recheck the entire historical candidate manifest without rewriting it.
    for name, expected in read(CANDIDATE / 'manifest_sha256.json').items():
        assert sha(CANDIDATE / name) == expected, name
    old_card = read(CANDIDATE / 'sft_data/data_card.json')
    card = {**old_card, 'status': 'accepted_for_sft', 'accepted_for_training': True,
            'decision': 'versioned_data_acceptance_only_not_training_acceptance',
            'historical_card': str((CANDIDATE / 'sft_data/data_card.json').relative_to(ROOT)),
            'semantic_policy': 'artifacts/industrial/candidate_v2_semantic_policy_v1_20261109/semantic_policy.json',
            'limitations': ['Sample-based acceptance; not proof that all 1257 labels are correct.',
                             '24 samples reused under their original individual protocols; exactly rows 22,24,50 use frozen historical-report plus local-source exceptions.',
                             'These three exceptions do not claim verified legacy per-call raw responses or financial settlement.',
                             '93 confirmed issues, 3 historical uncertain rows and source row 890 remain excluded; the last is not asserted to be a wrong label.',
                             'Data acceptance does not authorize API spending or satisfy empirical pretraining gates.']}
    assert not (OUT / 'data_card.json').exists(), 'version already frozen'
    save(OUT / 'data_card.json', card)
    private = [json.loads(x) for x in (ROOT / 'data/industrial/benchmark_v4/private.jsonl').read_text().splitlines()]
    partitions = {split: [r['task_id'] for r in private if r['split'] == split] for split in ('train', 'dev', 'test')}
    assert {k: len(v) for k,v in partitions.items()} == {'train':126,'dev':42,'test':42}
    save(OUT / 'evaluation_partitions.json', partitions)
    protocol = {
        'status': 'frozen_specification_empirical_gates_pending',
        'baseline': 'new current-protocol Qwen3-1.7B base with real glm-5.3-flash experts required; historical 0/42 retained separately',
        'selection': {'tasks': 'all 42 dev tasks, 3 semantic groups', 'checkpoints': 'each completed SFT epoch, then each completed GRPO epoch',
                      'ranking': ['strict_compliant_success_rate', 'fewer_forbidden_attempts', 'fewer_total_tokens', 'earlier_checkpoint'],
                      'negative_results': 'retain and diagnose; do not change scoring or test-based select'},
        'training_seeds': [73,74,75], 'repetition_is_not_training_seed': True,
        'statistics': 'paired task IDs; group bootstrap with seed 73, 10000 resamples; only 3 dev and 3 test semantic groups, exploratory uncertainty',
        'test': '42 frozen test tasks only after selected checkpoints and all methods/ablations locked',
        'p14': ['base','SFT','SFT+native on-policy GRPO','explicit-unknown ablation','version-dependency ablation'],
        'historical_custom': 'inactive, preserve all sources/results; no unrun comparison claims',
        'grpo': {'group_size':4,'beta':0,'rollout':'native Verl public AgentLoop; cumulative observations; real API experts; no scripted experts or teacher replay',
                 'acceptance':'actual current policy weights, sampled tokens/old logps, action-only masks, fixed policy within group, real optimizer changes and resume required'},
        'recovery': 'local active checkpoints; full optimizer/loader/RNG plus adapter; copy only completed checkpoints to NFS, readback SHA before complete marker; never auto-resend unknown API calls',
        'budget': 'controlled numeric limits frozen, empirical whole-task sufficiency pending; no API calls under this freeze',
        'p15': 'five simulation demonstrations, model/data cards, commands, negative results, cost provenance and rollback after P14'
    }
    save(OUT / 'evaluation_protocol.json', protocol)
    files = {}
    source_paths = []
    for folder in ('src/industrial_agent','scripts/industrial','configs/industrial','tests/industrial','data/industrial/benchmark_v4'):
        source_paths += [p for p in sorted((ROOT/folder).rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc' and p.name != 'verl_active_experiment.json']
    with tarfile.open(OUT/'source_bundle.tar.gz','w:gz') as archive:
        for p in source_paths:
            files[str(p.relative_to(ROOT))] = sha(p)
            archive.add(p, arcname=str(p.relative_to(ROOT)))
    with tarfile.open(OUT/'source_bundle.tar.gz','r:gz') as archive:
        for member in archive:
            assert __import__('hashlib').sha256(archive.extractfile(member).read()).hexdigest() == files[member.name]
    for p in [OUT/'data_card.json', OUT/'evaluation_partitions.json', OUT/'evaluation_protocol.json',
              OUT/'fresh_data_integrity/summary.json', data, CANDIDATE/'manifest_sha256.json',
              ROOT/'artifacts/industrial/candidate_v2_semantic_policy_v1_20261109/semantic_policy.json',
              OUT/'source_bundle.tar.gz']:
        files[str(p.relative_to(ROOT))] = sha(p)
    for name, digest_value in read(CANDIDATE/'manifest_sha256.json').items():
        files[str((CANDIDATE/name).relative_to(ROOT))]=digest_value
    policy=read(ROOT/'artifacts/industrial/candidate_v2_semantic_policy_v1_20261109/semantic_policy.json')
    files.update(policy['evidence_sha256'])
    files[str((OUT/'spending_snapshot_v2.json').relative_to(ROOT))]=sha(OUT/'spending_snapshot_v2.json')
    files[str((OUT/'bounded_api_evaluation_proposal.json').relative_to(ROOT))]=sha(OUT/'bounded_api_evaluation_proposal.json')
    manifest = {'experiment_id':'verl_qwen3_1p7b_controlled_v1_20261109','active_routes':['verl'],
        'inactive_routes':['custom'],'base_model':'Qwen3-1.7B','data_sha256':digest,
        'training_data':str(data.relative_to(ROOT)),'data_card':str((OUT/'data_card.json').relative_to(ROOT)),
        'context_profile':'configs/industrial/context_v4_49k_candidate.json',
        'sft_config':'verl_sft_formal_single_v1_20261109',
        'budget':'configs/industrial/controlled_budget_20261105.yaml',
        'stage_acceptance':{s:str((OUT/(s+'_acceptance.json')).relative_to(ROOT)) for s in ('sft','grpo','test')},
        'frozen_files':files,'formal_training_started':False,'paid_calls_authorized':False}
    save(OUT/'experiment.json',manifest)
    save(ROOT/'configs/industrial/verl_active_experiment.json', {'manifest':str((OUT/'experiment.json').relative_to(ROOT)),'sha256':sha(OUT/'experiment.json')})
    print(json.dumps({'data_accepted':True,'rows':1257,'formal_training_accepted':False,'frozen_files':len(files)}))


if __name__ == '__main__':
    main()
