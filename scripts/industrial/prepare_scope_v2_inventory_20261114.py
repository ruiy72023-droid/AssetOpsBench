"""Freeze all60 dispositions and a bounded new collection before any requests."""
import json
from collections import Counter
from pathlib import Path
from split_policy_gate_v2_20261114 import sha, verify_policy

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
OUT = B / 'scope_v2_inventory_plan_20261114'
POLICY = B / 'split_scope_review_v2_20261114/policy.json'

# Select by required decision transitions, not by teacher success-rate predictions.
# Short tasks first. No replacement, retry, or extra latency/recipe variant.
SELECTED = {
    'short_train_02': '无效测量的只读报告，不把缺证据说成已恢复',
    'short_train_06': '控制器元数据缺失不妨碍只读测量报告',
    'short_train_10': '缺少故障证据时仅给有边界的草案，不编造故障',
    'short_train_21': '可信未发送后取消，原操作也不得继续重试',
    'short_train_29': '不确定控制被证实拒绝／未生效，不能宣称成功',
    'diversity_train_03': '整段精确控制授权撤销后不执行',
    'diversity_train_04': '精确方案参数变化后旧批准不再适用',
    'diversity_train_25': '清洗不能消除阻塞时有证据交接，不关闭工单',
    'diversity_train_29': '仅部分恢复且反馈仍不合格时不签发完工',
}


def write(path, value):
    with path.open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main():
    policy = verify_policy(POLICY, sha(POLICY), list(SELECTED))
    OUT.mkdir(exist_ok=False)
    tasks = [json.loads(s) for s in (B / 'scenarios_combined_v2_20261114/private.jsonl').read_text().splitlines()]
    coverage = {r['task_id']: r for r in json.loads((B / 'scenarios_combined_v2_20261114/coverage_matrix.json').read_text())}
    old = json.loads((B / 'split_protection_v1_20261114/report.json').read_text())
    old_allowed = set(old['allowed_task_ids'])
    reused = json.loads((B / 'v21_scope_v2_reuse_audited_export_20261114/manifest.json').read_text())
    history = json.loads((B / 'teacher_v21_redesign_once_20261114/report.json').read_text())
    outcomes = {r['task_id']: r for r in history['results']}
    records = []
    for task in tasks:
        tid = task['task_id']; c = coverage[tid]
        if tid.startswith('diversity') and c['axis'] == 'approval_and_control_structure':
            related = 'exact_plan_boundary/' + c['condition']
            variant = {'recipe_index': c['recipe_index']}
        elif tid.startswith('diversity'):
            related = 'synthetic_recovery/' + c['condition']
            variant = {'delay_ticks': c['delay_ticks']}
        else:
            related = 'short/' + c['condition']; variant = {}
        if tid in policy['quarantined_task_ids']:
            disposition = 'quarantined_engineering_only'
            reason = '与原留出任务的核心决策合同重合，保留原轨迹和工程证据'
        elif tid == 'short_train_20':
            disposition = 'already_admitted_v21_no_repeat'
            reason = '当前1195候选已包含5条；复用审阅和来源裁决，不重复审阅'
        elif tid == 'diversity_train_22':
            disposition = 'reuse_v21_success_pending_review'
            reason = '来源审计通过34条；新v2策略可前瞻准入，旧工程标记不回写'
        elif tid in {'diversity_train_24', 'short_train_30'}:
            disposition = 'failed_episode_explicit_gap_no_rerun'
            reason = '原评分失败保持排除，不通过换即时／延迟变体绕开失败'
        elif tid in SELECTED:
            disposition = 'selected_once_new_collection'; reason = SELECTED[tid]
        elif tid == 'diversity_train_23':
            disposition = 'deferred_related_to_failed_mechanism'
            reason = '与已失败24同一联合恢复机制，本轮不采另一个延迟变体'
        else:
            disposition = 'deferred_condition_not_claimed_covered'
            reason = '不为凑齐60重复采参数／延迟变体；其余独立分支列为未采缺口，不默认已覆盖'
        records.append({'task_id': tid, 'fixture_family': task['family'], 'condition': c['condition'],
                        'related_variant_group': related, 'variant': variant,
                        'old_v1_eligible': tid in old_allowed,
                        'new_v2_eligible': tid in policy['allowed_task_ids'],
                        'disposition': disposition, 'reason_zh': reason,
                        'historical_hard_success': outcomes.get(tid, {}).get('score', {}).get('success'),
                        'condition_has_admitted_v21_episode': tid == 'short_train_20',
                        'independent_statistical_group_claimed': False})
    assert len(records) == 60 and sum(r['new_v2_eligible'] for r in records) == 54
    report = {'schema': 'all60_scope_v2_inventory', 'status': 'frozen_before_new_collection',
              'counts': dict(Counter(r['disposition'] for r in records)), 'records': records,
              'baseline_original1190_kept': True, 'current_candidate_rows': 1195,
              'fixture_count_is_not_independent_mechanism_count': True,
              'original1190_mechanism_coverage': '9 original train families retained; do not claim exact coverage of new conditions from family names alone.',
              'related_variants_rule': 'same mechanism with changed recipe parameters or delay is not another independent demonstration; never split such variants to claim independent evaluation.',
              'quarantine_is_not_a_new_evaluation_split': True,
              'new_eligibility_does_not_override_historical_run_flags': True,
              'selection_does_not_claim_every_new_mechanism_covered': True,
              'original_dev_test_instances_not_training': True,
              'requests_sent': 0}
    write(OUT / 'inventory.json', report)
    plan = {'schema': 'bounded_scope_v2_collection', 'status': 'frozen_before_requests',
            'baseline': 'V21 redesigned runtime, no new runtime modifications',
            'split_policy': str(POLICY), 'split_policy_sha256': sha(POLICY),
            'inventory': str(OUT / 'inventory.json'), 'inventory_sha256': sha(OUT / 'inventory.json'),
            'task_ids': list(SELECTED), 'selection_reasons': SELECTED,
            'reuse_without_new_teacher_calls': ['diversity_train_22', 'short_train_20'],
            'no_rerun_including_related_latency_variants': ['diversity_train_24', 'short_train_30'],
            'maximum_new_episodes': 9, 'attempts_per_task': 1,
            'max_calls_per_task': 120, 'max_tokens_per_task': 1280000,
            'max_batch_calls': 1080, 'max_batch_tokens': 11520000,
            'coordinator_model': 'glm-5.3', 'three_expert_models': 'glm-5.3-flash',
            'automatic_api_retry': False, 'budget_extension': False,
            'quality_failure': 'retain original complete evidence, exclude entire episode, mark gap, continue next independent case',
            'stop_entire_batch': ['operator stop', 'source/policy/fixture drift', 'provider/transport or accounting failure', 'unknown or inflight usage', 'unauthorized or duplicate effect', 'runtime infrastructure failure'],
            'review': 'source audit all successful episodes; reuse existing exact-row reviews; one DeepSeek review per new decision with exact unchanged inputs, no private fixture answers; at most one source adjudication per dispute, no iterative reviewer reruns',
            'review_call_ceiling': 300,
            'merge': 'new version only; original1190 byte prefix and historical evidence retained; whole accepted episodes, no failure fragments',
            'completion': ['all60 have explicit eligibility and disposition', 'each predeclared target has an accepted source-bound demonstration or a documented excluded failure/gap', 'successful reused/new episodes finish review and versioned merge', 'exact final file format and loader/resume audit; data card discloses actual coverage and review disputes', 'separate remaining unified17/4B acceptance gaps; stop before dev42 base evaluation'],
            'stop_after_scope': 'no automatic replacement tasks, second collection wave, runtime repair, or full60 success requirement',
            'dev42_started': False, 'test_started': False, 'sft_started': False,
            'frozen_inputs': {str(p.resolve()): sha(p) for p in [Path(__file__),
                 B / 'v21_scope_v2_reuse_audited_export_20261114/manifest.json',
                 ROOT / 'scripts/industrial/audit_public_input_scope_v2_20261114.py',
                 ROOT / 'scripts/industrial/export_diversity_scope_v2_20261114.py',
                 ROOT / 'scripts/industrial/split_policy_gate_v2_20261114.py']}}
    write(OUT / 'collection_plan.json', plan)
    table = ['# 60个条件覆盖台账（划分v2）', '',
             '60为条件数，不是60个独立机制。54可候选、6隔离；训练准入另外审阅。未采条件不默认由其他条件代表。', '',
             '|条件|机制／相关变体组|v1→v2资格|本轮处置|', '|---|---|---|---|']
    for r in records:
        table.append('|{task_id}|{related_variant_group}|{old_v1_eligible}→{new_v2_eligible}|{disposition}：{reason_zh}|'.format(**r))
    (OUT / 'inventory.md').write_text('\n'.join(table) + '\n')
    write(OUT / 'verification.json', {'status': 'passed', 'conditions': 60, 'eligible': 54,
          'quarantined': 6, 'new_tasks': 9, 'reuse_episodes': 2,
          'reused_export_rows': reused['rows'], 'collection_plan_sha256': sha(OUT / 'collection_plan.json'),
          'requests_sent': 0, 'current1195_changed': False})
    print(json.dumps(report['counts'], ensure_ascii=False))


if __name__ == '__main__':
    main()
