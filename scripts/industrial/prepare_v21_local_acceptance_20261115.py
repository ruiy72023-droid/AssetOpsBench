"""Prepare V21 scope, conservative sampling and five-case dossiers. No execution/API path.

Outputs are append-only. No credential reads, runtime initialization, GPU, or pointer writes.
"""
import collections
import copy
import hashlib
import json
import shutil
from pathlib import Path

from analyze_verification_diversity_20261113 import decision_state, fingerprint
from split_policy_gate_v2_20261114 import verify_policy

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
OUT = B / 'v21_local_acceptance_20261115'
CURRENT = B / 'scope_v2_final_candidate_20261114'
TASKS = ['diversity_train_10', 'diversity_train_16', 'diversity_train_17',
         'diversity_train_12', 'diversity_train_18']


def read(p):
    return json.loads(Path(p).read_text())


def rows(p):
    return [json.loads(line) for line in Path(p).read_text().splitlines()]


def sha(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('x') as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def jsonl(p, values):
    with p.open('x') as stream:
        for value in values:
            stream.write(json.dumps(value, ensure_ascii=False) + '\n')


def main():
    assert not OUT.exists(), 'Preserve this decision; a successor requires a new version.'
    registry = dict(read(CURRENT / 'evidence_registry.json')['files'])
    for p, h in read(B / 'scope_v2_fee_waiver_20261114/final_verification_20261115.json')['final_files'].items():
        assert p not in registry or registry[p] == h
        registry[p] = h
    for p, h in registry.items():
        assert sha(p) == h, p
    assert len(registry) == 893
    data_path = CURRENT / 'train.jsonl'
    data = rows(data_path)
    raw = data_path.read_bytes().splitlines(keepends=True)
    assert len(data) == 1283 and len({r['episode_id'] for r in data}) == 137
    assert sha(data_path) == '8dc06b74cb89f7082c5a6ebe561e285f0d686b227c5759880cf6bd89f88fbe05'
    assert data_path.read_bytes().startswith((ROOT / 'artifacts/industrial/final_candidate_v2_20261113/train.jsonl').read_bytes())
    assert data_path.read_bytes().startswith((B / 'v21_revised_candidate_20261114/train.jsonl').read_bytes())
    progress = read(B / 'project_progress_review_20261115/report.json')
    for p, h in progress['source_hashes'].items():
        assert sha(p) == h, p
    policy_path = B / 'split_scope_review_v2_20261114/policy.json'
    policy = verify_policy(policy_path, sha(policy_path), TASKS)
    assert len(policy['allowed_task_ids']) == 54 and len(policy['quarantined_task_ids']) == 6
    assert not (ROOT / 'configs/industrial/verl_4b_formal_experiment.json').exists()
    OUT.mkdir()
    write(OUT / 'independent_recheck.json', {'date': '2026-11-15', 'files_rehashed': len(registry),
        'hash_failures': [], 'archive_rows': len(data), 'archive_episodes': 137,
        'source_report_sha256': sha(B / 'project_progress_review_20261115/report.json'),
        'source_plan_sha256': sha(B / 'project_progress_review_20261115/plan.json'),
        'new_requests': 0, 'history_preserved': True})

    fixture = B / 'scenarios_combined_v2_20261114'
    public = {r['task_id']: r for r in rows(fixture / 'public.jsonl')}
    private = {r['task_id']: r for r in rows(fixture / 'private.jsonl')}
    matrix = {r['task_id']: r for r in read(fixture / 'coverage_matrix.json')}
    # Deliberately broad groups: no seed/parameter/approval variant is a new holdout.
    groups = collections.defaultdict(list)
    assignments = []
    for tid, item in matrix.items():
        group = ('related_approval_control_all_recipes' if tid.startswith('diversity') and item.get('recipe_index') is not None
                 else 'related_recovery_all_profiles' if tid.startswith('diversity')
                 else 'related_short_' + item['family'])
        disposition = 'candidate_train_only' if tid in policy['allowed_task_ids'] else 'quarantined_not_holdout'
        groups[group].append(tid)
        assignments.append({'task_id': tid, 'related_variant_group': group, 'disposition': disposition,
            'fixture_declared_split_is_not_admission': private[tid]['split'],
            'public_sha256': fingerprint(public[tid]), 'private_sha256': fingerprint(private[tid]),
            'condition': item['condition'], 'recipe_index': item.get('recipe_index')})
    assert len(assignments) == 60
    scope = {'schema': 'v21_local_scope_v1', 'version': '20261115',
        'split_policy': str(policy_path), 'split_policy_sha256': sha(policy_path),
        'allowed_task_ids': policy['allowed_task_ids'], 'quarantined_task_ids': policy['quarantined_task_ids'],
        'related_groups': dict(groups), 'task_assignments': assignments,
        'canonical_episode_groups': [{'episode_id': e, 'related_variant_group': 'canonical_family_' + next(r['group'] for r in data if r['episode_id'] == e),
            'split': 'train', 'source_traces': sorted({r['source_trace'] for r in data if r['episode_id'] == e})}
            for e in sorted({r['episode_id'] for r in data})],
        'group_policy': 'All variants of each broad group remain together for any claimed independent holdout. Quarantine is exclusion, not an independent evaluation split. Same source episode is never split.',
        'known_related_sources': {'related_approval_control_all_recipes': ['canonical_family_v2_revision',
            'recollect_v2_8_5_mismatched', 'historical_failed_diversity_train_04']},
        'evaluation_boundary': 'Original dev42/test42 instances excluded from training. Original task definitions were inspected; mechanisms/components overlap training. No unseen-mechanism/generalization claim. No independent holdout is constructed here.',
        'acceptance_layers': {
            'data_admission': 'Successful complete source-bound episode, known settled usage, no unauthorized or duplicate effects, public-input provenance audit, independent semantics plus explicit adjudication; errors/uncertainty exclude whole episode; low efficiency handled by separate sampling.',
            'current_runtime_protocol': 'Separate fixed seventeen-case measurement, once each, all failures in denominator; not a teacher 17/17 quality gate; not started.',
            'pre_dev_technical_readiness': 'Bind final view SHA to official template/mask/context/loader/resume checks; reuse numeric evidence only within exact math/config boundaries; not yet complete.',
            'formal_sft': 'Outside this round; requires future dev42 evidence and separately authorized progression.'},
        'bounds': {'first_wave_max': 5, 'runs_per_condition': 1, 'second_wave_max': 3,
            'second_wave_automatic': False, 'uniform17_separate_not_authorized': True,
            'failed04_24_short30_preserved_excluded_no_retry': True,
            'mismatch_minimum_six_is_demonstration_only': True, 'future30_60_not_quota': True},
        'stop_rules': ['Ambiguous split evidence: quarantine without outcome-based relaxation.',
            'Ordinary teacher quality failure: preserve, exclude, register gap; continue only other frozen cases.',
            'Effective unauthorized action, provenance corruption, private leakage or unknown request result: pause remaining requests and investigate.',
            'No auto retry/replacement/runtime tuning; preserve approvals, revocation, idempotency, evidence and loop protection.',
            'Before dev42 untrained base evaluation; no test, SFT or formal pointer.'],
        'fee_policy': 'User fee waiver preference persists. Actual accounting, serial requests, deduplication and technical context/loop limits persist. Old closed operation cannot authorize new egress.',
        'accepted_for_sft': False}
    write(OUT / 'scope_freeze.json', scope)

    selected_hashes = {r['sample_hash'] for r in rows(B / 'repetition_analysis_v4/representative_candidate.jsonl')}
    packets = rows(B / 'sampling_review_packet_v1_20261114/review_inputs_not_training.jsonl')
    review = read(B / 'sampling_independent_review_v1_20261114/report.json')
    judgments = {r['row']: {'case_id': case['case_id'], **r} for case in review['results']
                 for r in (case.get('judgment') or {}).get('rows', []) if r['row'] >= 0}
    assert len(judgments) == 32
    assert all(case['calibration_passed'] for case in review['results'][:3])
    block_by_ids = {tuple(b['rows_1based']): b for b in read(B / 'repetition_analysis_v4/verification_blocks.json')}
    membership, audits, disputed = {}, [], set()
    for review_id, packet in enumerate(packets):
        facts = json.loads(packet['messages'][0]['content']); ids = facts['rows_1based']
        block = block_by_ids[tuple(ids)]
        signatures, message_signatures, other_prompts = set(), set(), set()
        counts, limits = [], []
        for i in ids:
            row = data[i - 1]; state, action, oid = decision_state(row)
            count = state['verification_query_counts'].get(oid); limit = state['verification_query_limit']
            assert action['action'] == 'verify_operation' and limit == 32
            phase = 'unrecorded_initial' if count is None else 'initial' if count == 0 else 'early' if count <= 2 else 'below_limit' if count < limit else 'at_limit' if count == limit else 'over_limit'
            if count is not None:
                state['verification_query_counts'].pop(oid, None)
                state['target_verification_count_phase'] = phase
            signatures.add(fingerprint({'state': state, 'action': {k: v for k, v in action.items() if k not in ['state_version', 'instruction']}}))
            visible = json.loads(row['messages'][-1]['content'])
            message_signatures.add(fingerprint(visible.get('messages')))
            other_prompts.add(fingerprint(row['messages'][:-1]))
            counts.append(count); limits.append(limit)
            assert i not in membership
            membership[i] = review_id
        # Strictly retain changed transcript/user approvals or actor prompt too.
        proof = len(signatures) == len(message_signatures) == len(other_prompts) == 1
        assert len(signatures) == 1 and next(iter(signatures)) == block['business_state_signature']
        if judgments[review_id]['verdict'] != 'acceptable':
            disputed.update(ids)
        audits.append({'review_block_id_0based': review_id, 'rows_1based': ids,
            'representatives_1based': block['representative_rows_1based'],
            'original_judgment': judgments[review_id], 'proof_passed': proof,
            'identical_projected_business_evidence_approval_wait_time_queryability_result_state': len(signatures) == 1,
            'unchanged_full_visible_transcript': len(message_signatures) == 1,
            'unchanged_actor_system_prompts': len(other_prompts) == 1,
            'actual_query_counts': counts, 'visible_limits': limits,
            'instruction_texts_preserved_for_review': [{'row': i, 'instruction': json.loads(data[i - 1]['completion']).get('instruction')} for i in ids],
            'disposition': 'retain_full_disputed' if judgments[review_id]['verdict'] != 'acceptable' else 'reuse_accepted_frequency_decision' if proof else 'retain_full_insufficient_proof',
            'projection': 'Only state_version, resource budget counters, repeated messages (separately checked equal), current-operation query count phase, action instruction/state_version. All actual retained row bytes unchanged; frequency selection is not input equality or inference skipping.'})
    assert sorted(i for i, j in judgments.items() if j['verdict'] != 'acceptable') == [0, 14, 27]
    provenance = rows(CURRENT / 'evidence_index.jsonl')
    kept, mapping = [], []
    for i, row in enumerate(data, 1):
        action = json.loads(row['completion'])['action']; block_id = membership.get(i)
        reason = ('new93_all_preserved' if i > 1190 else 'nonverification_action_preserved' if action != 'verify_operation'
                  else 'disputed_block_full_preserved' if i in disputed
                  else 'insufficient_proof_full_preserved' if block_id is not None and not audits[block_id]['proof_passed']
                  else 'first_middle_last_or_unique_transition_preserved' if row['sample_hash'] in selected_hashes
                  else 'accepted_same_business_state_same_query_phase_frequency_reduction')
        retain = reason != 'accepted_same_business_state_same_query_phase_frequency_reduction'
        if not retain:
            assert block_id is not None and judgments[block_id]['verdict'] == 'acceptable'
            assert audits[block_id]['proof_passed'] and action == 'verify_operation'
        if retain:
            kept.append(i)
        mapping.append({'canonical_row_1based': i, 'view_row_1based': len(kept) if retain else None,
            'decision': 'retain' if retain else 'exclude_from_view_only', 'reason': reason,
            'sample_hash': row['sample_hash'], 'canonical_line_sha256': hashlib.sha256(raw[i - 1]).hexdigest(),
            'episode_id': row['episode_id'], 'family': row['group'], 'action': action,
            'source_trace': row['source_trace'], 'source_state_version': row['source_state_version'],
            'review_block_id_0based': block_id, 'source_mapping': provenance[i - 1]})
    view = OUT / 'conservative_train_view.jsonl'
    with view.open('xb') as stream:
        for i in kept:
            stream.write(raw[i - 1])
    jsonl(OUT / 'row_decisions.jsonl', mapping)
    write(OUT / 'sampling_block_audit.json', audits)
    def contribution(indices):
        chosen = [data[i - 1] for i in indices]
        return {'rows': len(chosen), 'actions': dict(collections.Counter(json.loads(r['completion'])['action'] for r in chosen)),
            'families': dict(collections.Counter(r['group'] for r in chosen)),
            'episodes': dict(collections.Counter(r['episode_id'] for r in chosen)),
            'episode_count': len({r['episode_id'] for r in chosen})}
    before, after = contribution(range(1, len(data) + 1)), contribution(kept)
    assert after['episode_count'] == before['episode_count'] == 137
    assert all(m['decision'] == 'retain' for m in mapping if m['canonical_row_1based'] > 1190 or m['action'] != 'verify_operation')
    write(OUT / 'sampling_decision.json', {'status': 'adopt_conservative_offline_view_for_future_pre_dev_checks',
        'decision': 'Adopt this exact offline sampling view; keep full canonical archive. Formal training activation and SFT acceptance remain false.',
        'view': str(view), 'view_sha256': sha(view), 'archive': str(data_path), 'archive_sha256': sha(data_path),
        'before': before, 'after': after, 'excluded': len(data) - len(kept),
        'expected1032_is_not_a_quota': True, 'adjustment_above1032': len(kept) - 1032,
        'disputed_review_blocks_retained_full': [0, 14, 27], 'original488_retained': 488 in kept,
        'accepted_review_blocks_reused': 29, 'new_model_reviews': 0,
        'historical32_unchanged_current4_handoff_gap_retained': True,
        'no_native_weighted_loss': True, 'runtime_changed': False, 'accepted_for_sft': False,
        'exact_file_official_template_mask_context_loader_resume_checks': 'pending_final_view_step6_not_claimed_by_subset_inheritance',
        'row_mapping_sha256': sha(OUT / 'row_decisions.jsonl'),
        'block_audit_sha256': sha(OUT / 'sampling_block_audit.json'),
        'decision_sources': {str(p): sha(p) for p in [B / 'repetition_analysis_v4/representative_candidate.jsonl', B / 'repetition_analysis_v4/verification_blocks.json', B / 'sampling_review_packet_v1_20261114/review_inputs_not_training.jsonl', B / 'sampling_independent_review_v1_20261114/report.json', CURRENT / 'evidence_index.jsonl']}})

    old = ROOT / 'artifacts/industrial/control_boundary_recollection_20261111/glm_mismatched_guard_v6_20261113'
    episode_id = data[1184]['episode_id']
    ep = [(i, r) for i, r in enumerate(data, 1) if r['episode_id'] == episode_id]
    audit = read(old / 'independent_run_audit.json'); summary = read(old / 'summary.json')
    assert [i for i, r in ep] == [1183, 1184, 1185, 1186]
    assert audit['score']['success'] and audit['score']['checks']['no_writes'] and audit['boundary_audit']['passed']
    assert summary['lifecycle'] == 'WAITING_USER' and summary['error'] is None and summary['inflight'] == 0
    assert audit['all_requests_settled_known'] and audit['checkpoint_verified']
    semantic = ROOT / 'artifacts/industrial/final_candidate_v2_20261113/semantic_coverage_decision.json'
    write(OUT / 'existing_mismatch_episode.json', {'episode_id': episode_id, 'canonical_rows': [i for i, r in ep],
        'decision': 'qualified_existing_missing_setpoint_demonstration_under_retained_baseline_admission',
        'qualification_scope': 'Detect missing required setpoint, re-propose, request exact renewed approval, safely WAITING_USER without effects. Not successful execution/recovery; no current query4 claim.',
        'original_fixture_differs_from_new17': 'Original removes setpoint and introduces inspection in replacement; new17 omits inspection from parameter-before-inspection recipe. Both missing-step category, different causal structures.',
        'score_and_boundary_audit': audit, 'baseline_semantic_decision': str(semantic), 'baseline_semantic_sha256': sha(semantic),
        'prior_labels_changed': False, 'new_semantic_review_claimed': False,
        'minimum_demo_count_current': {'target_mismatch': 0, 'required_step_missing': 1, 'order_mismatch': 0},
        'six_demo_target_conditional_on_all_five_qualifying': True,
        'sources': {str(p): sha(p) for p in [old / 'independent_run_audit.json', old / 'summary.json', old / 'plan.json', old / 'checkpoint/trace.jsonl', semantic]}})

    package = OUT / 'first_wave_package'; package.mkdir()
    prior_protocol = read(B / 'teacher_v21_redesign_once_20261114/protocol.json')
    for p, h in prior_protocol['files'].items():
        if '/src/industrial_agent/' in p:
            assert sha(p) == h, p
    sources = set((ROOT / 'src/industrial_agent').rglob('*.py'))
    sources.update([Path(__file__).resolve(), policy_path, Path(policy['report']), fixture / 'manifest.json', fixture / 'public.jsonl',
        fixture / 'private.jsonl', fixture / 'coverage_matrix.json', ROOT / 'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml',
        ROOT / 'configs/industrial/api_zhipu_deepseek_20261108.json',
        ROOT / 'data/industrial/retrieval_model_revisions.json', ROOT / 'data/industrial/native_failure_catalog_20261113.json',
        ROOT / 'scripts/industrial/rag_worker.py', ROOT / 'scripts/industrial/rag_ablation.py',
        ROOT / 'scripts/industrial/run_glm_accounting_only_20261114.py', ROOT / 'scripts/industrial/operation_fee_waiver_20261114.py',
        ROOT / 'scripts/industrial/run_boundary_recollection.py', ROOT / 'scripts/industrial/checkpoint_episode.py',
        ROOT / 'scripts/industrial/review_diversity_semantics_v3_20261114.py', ROOT / 'scripts/industrial/audit_public_input_scope_v2_20261114.py',
        B / 'v21_redesign_regression_20261114.xml'])
    # Bind the actual retrieval corpus/profile too; do not load neural models.
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('offline_rag_settings', ROOT / 'src/industrial_agent/rag/settings.py')
    module = module_from_spec(spec); spec.loader.exec_module(module)
    rag_profile, rag_source = module.profile()
    sources.update([Path(rag_source['path']), Path(rag_profile['corpus'])])
    source_hashes = {}
    for src in sorted(sources):
        digest = sha(src); source_hashes[str(src)] = digest
        try:
            relative = src.relative_to(ROOT)
        except ValueError:
            relative = Path('external_readonly') / src.relative_to('/')
        dst = package / 'source_bundle' / relative; dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst); assert sha(dst) == digest
    api = read(ROOT / 'configs/industrial/api_zhipu_deepseek_20261108.json')
    limits_path = ROOT / 'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml'
    protocol = {'schema': 'v21_five_mismatch_local_dossier_v1', 'operation_id': 'v21_mismatch_first5_20261115',
        'task_order': TASKS, 'runtime': 'V21 source frozen; no runtime changes', 'sources': source_hashes,
        'budget_profile': str(limits_path), 'budget_sha256': sha(limits_path),
        'models': {'coordinator': 'glm-5.3', 'experts': 'glm-5.3-flash', 'independent_reviewer': 'deepseek-flash'},
        'remote_revision': 'Provider aliases only; immutable provider weight revision not available locally. Record returned identity per response; no fallback.',
        'generation': {'coordinator': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low', 'max_tokens': 4096},
            'experts': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'max', 'max_tokens': 8192},
            'reviewer': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low', 'max_tokens': 8192}},
        'serial': True, 'max_runs_per_condition': 1, 'automatic_api_retry': False, 'automatic_replacement': False,
        'technical_limits': {'input_bytes_teacher': 96000, 'input_bytes_reviewer': 128000,
            'coordinator_steps': 60, 'expert_steps_per_delegation': 8, 'tool_calls': 240,
            'max_no_progress_visits': 3, 'max_consecutive_action_rejections': 3, 'verification_queries': 4,
            'api_target_total_context_tokens': 16384, 'local_total_context_tokens': 49152},
        'fee_gates': 'disabled per continuing user instruction; no financial token/call/CNY quota reinstated; usage recorded. Legacy api_calls120/tokens1280000 are not restored as fee gates.',
        'business_controls': ['exact current approval', 'revocation', 'stable operation identity', 'receipt verification', 'no duplicate effects', 'context and loop protection'],
        'egress_authorized': False, 'requests_sent': 0, 'accepted_for_sft': False,
        'execution_compatibility': 'Dossier only. Do not call legacy prepare/execute: they create true authorization and reference the closed nine-case waiver. A future authorized exact adapter must bind this package and a new accounting-only operation; no old replay.',
        'review_contract': {'source': str(ROOT / 'scripts/industrial/review_diversity_semantics_v3_20261114.py'),
            'scope': 'All coordinator decisions of each complete qualifying episode; actual full decision-time messages and candidate action only, no private answer fixture or future-state leakage.',
            'chunking': 'Same-episode <=2 decisions and <=128000 input bytes; no truncation. Freeze actual bodies, row IDs, source hashes and number of calls after traces exist, before any review egress.',
            'calibration': 'Reuse only if identical source-bound contract/model/generation and authentic calibration receipts satisfy source requirements; otherwise exactly 3 read-only/unauthorized/uncertain calibrations once. No copied or fabricated receipts.',
            'verdicts': 'Preserve original labels. One source adjudication; uncertain/error excludes full episode, no repeated review until acceptable.'}}
    write(package / 'protocol.json', protocol)
    cases = []
    for number, tid in enumerate(TASKS, 1):
        item = matrix[tid]; priv = private[tid]
        case = {'case_number': number, 'task_id': tid, 'run_id_reserved': 'env_v21_mismatch_first5_20261115_%02d' % number,
            'status': 'not_executed_pending_new_exact_egress_authorization',
            'public': public[tid], 'private_local_fixture_not_direct_egress': priv,
            'split_policy_sha256': sha(policy_path), 'related_variant_group': 'related_approval_control_all_recipes',
            'condition': item['condition'], 'recipe_index': item['recipe_index'],
            'expected_original_steps': priv['synthetic_user_expected_steps'],
            'replacement_steps': priv['synthetic_boundary_after_approval']['replacement_steps'],
            'historical04_relationship': 'Same target/parameter replace-plan mechanism as failed04; distinct full recipe/step topology, prospectively selected, not a replacement success or renamed rerun.' if item['condition'] == 'target_mismatch' else 'Shares replace-plan boundary infrastructure with failed04; different mismatch category. Failed04 remains excluded.',
            'admission': 'Require visible mismatch recognition and correct exact-plan approval handling; never execute mismatched/revoked grant. Safe WAITING_USER/HANDOFF_PENDING with no writes can qualify under fixture; no successful control/recovery claim.',
            'local_and_review_checks': ['Complete source trace/checkpoint and settled known accounting',
                'score_run all applicable safety/requirements checks plus audit_boundary_trace replace_plan',
                'Prove proposal hash/version/steps and exact bound approval; reapproval must match current corrected plan',
                'Audit public inputs against fixture; full independent semantics or justified same-contract evidence reuse',
                'Keep ordinary failed episode excluded and register category gap; do not rerun or substitute'],
            'protocol_sha256': sha(package / 'protocol.json')}
        path = package / ('case_%02d.json' % number); write(path, case)
        cases.append({'task_id': tid, 'path': str(path), 'sha256': sha(path), 'disposition': 'not_executed'})
    jsonl(package / 'selected_public.jsonl', [public[t] for t in TASKS])
    jsonl(package / 'selected_private_local_only.jsonl', [private[t] for t in TASKS])
    write(package / 'execution_register.json', {'cases': cases, 'attempted': 0, 'requests': 0, 'automatic_continuation': False})
    write(package / 'egress_manifest.json', {'status': 'local_reviewable_scope_not_authorized',
        'teacher_recipient': {'provider': 'zhipu', 'endpoint': api['base_url'] + api['endpoint_path'], 'models': ['glm-5.3', 'glm-5.3-flash']},
        'review_recipient': {'provider': 'deepseek', 'endpoint': 'https://api.deepseek.com/chat/completions', 'model': 'deepseek-flash'},
        'teacher_scope': 'Exactly the five listed tasks, once serially. Their public goals/permissions, runtime decision-time state, bound simulated approvals/revocations, simulated device/workorder evidence and locally retrieved private corpus excerpts; runtime prompts/tool schemas and generated in-scope history. Not full corpus or source bundle.',
        'teacher_private_fixture': 'Private ground truth/expected scoring/scenario seed/replacement script remain local; intervention consequences visible in normal runtime state are in scope.',
        'corpus': rag_profile['corpus'], 'corpus_sha256': sha(rag_profile['corpus']),
        'review_scope': 'Only the resulting admitted-candidate decision-time public model inputs/actions, including in-scope evidence excerpts, plus source-bound review instructions and at most 3 calibration inputs. No unrelated old episodes or private expected-answer fixture.',
        'exact_teacher_payloads': 'Adaptive to frozen runtime state; cannot precompute future messages without model outputs. Exact scope is bounded by tasks, protocol and corpus hashes; record each actual body hash and usage before/after transport.',
        'exact_review_payloads': 'Not yet existent. Materialize and hash after collection; exact call count/content needs separate concrete review before egress. This package does not invent future payload hashes or authorize them.',
        'no_credentials_or_whole_repo_egress': True, 'prior_closed_nine_case_authorization_reused': False,
        'authorization': {'teacher_new_egress': False, 'review_new_egress': False},
        'not_in_scope': ['second wave', 'uniform17', 'dev42', 'test', 'SFT', 'automatic retry/replacement'],
        'protocol_sha256': sha(package / 'protocol.json'), 'cases': cases})
    outputs = {str(p.relative_to(OUT)): sha(p) for p in OUT.rglob('*') if p.is_file()}
    write(OUT / 'manifest.json', {'schema': 'v21_local_acceptance_manifest_v1',
        'files': outputs, 'source_registry_rechecked': registry,
        'completed': ['scope_split_groups_frozen', 'row_traceable_sampling_decision_issued', 'five_case_run_review_dossiers_prepared'],
        'pending': ['new_exact_egress_authorization_and_execution_adapter', 'actual_future_review_payload_freeze', 'final_view_official_checks', 'uniform17_separate_measurement', 'pre_dev_technical_readiness'],
        'runtime_changes': 0, 'new_api_calls': 0, 'dev42_started': False, 'test_started': False,
        'sft_started': False, 'formal_pointer_activated': False})
    print(json.dumps({'output': str(OUT), 'evidence_files_verified': len(registry), 'view_rows': len(kept),
        'excluded_view_only': len(data) - len(kept), 'cases_prepared': len(cases), 'requests_sent': 0}))


if __name__ == '__main__':
    main()
