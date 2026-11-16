"""Source-bound coverage inventory and proposed conditions, not teacher samples."""
import collections
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'artifacts/industrial/data_diversity_revision_20261113/short_workflow_expansion_v1_20261114'
CONDITIONS = {
    'v2_query': [
        'valid_low_flow_readonly', 'invalid_sensor_readonly', 'missing_sensor_readonly',
        'stale_sensor_readonly', 'sensor_recovers_after_wait', 'equipment_applicability_missing',
    ],
    'v2_draft': [
        'supported_evidence_draft_only', 'unknown_controller_no_fabrication', 'manual_revision_conflict',
        'missing_fault_evidence', 'device_revision_changes_during_draft', 'user_cancel_during_draft',
    ],
    'v2_create': [
        'pending_approval_no_write', 'explicit_rejection_no_write', 'exact_approval_create_once',
        'existing_active_workorder_check', 'required_information_missing', 'approval_binding_stale',
    ],
    'v2_pre_send': [
        'definitive_no_effect_same_operation_retry', 'restart_before_authorized_retry',
        'cancel_before_retry', 'approval_revoked_before_retry',
        'business_revision_changes_before_retry', 'unconfirmed_delivery_verify_before_retry',
    ],
    'v2_lost_receipt': [
        'create_applied_query_recovers_receipt', 'control_applied_query_recovers_receipt',
        'lookup_temporarily_unavailable', 'lookup_remains_unavailable_bounded_handoff',
        'unconfirmed_request_proven_not_applied', 'restart_verify_without_duplicate_effect',
    ],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    groups = collections.defaultdict(lambda: {'decisions': 0, 'episodes': set()})
    for line in source.open():
        row = json.loads(line)
        groups[row['group']]['decisions'] += 1
        groups[row['group']]['episodes'].add(row['episode_id'])
    inventory = {group: {'decisions': value['decisions'], 'episodes': len(value['episodes'])}
                 for group, value in sorted(groups.items())}
    matrix = []
    for group, conditions in CONDITIONS.items():
        for condition in conditions:
            matrix.append({'group': group, 'condition': condition, 'status': 'design_only',
                'split': 'train', 'group_related_variants_together': True,
                'requires_runtime_reachability': True, 'requires_teacher_trace': True,
                'requires_source_and_semantic_review': True, 'accepted_training_rows': 0})
    files = ['src/industrial_agent/environment/telemetry_profiles_20261114.py',
             'src/industrial_agent/environment/simulator.py', 'src/industrial_agent/runtime.py',
             'tests/industrial/test_telemetry_profiles_20261114.py',
             'scripts/industrial/plan_short_workflow_expansion_20261114.py']
    report = {'status': 'coverage_design_not_collected_or_accepted', 'date': '2026-11-14',
        'original_dataset': {'path': str(source.relative_to(ROOT)), 'sha256': sha(source)},
        'inventory': inventory, 'proposed_conditions': matrix,
        'target': 'Start with six distinct business conditions per short-workflow group; add trajectories based on uncovered branches and reviewed model failures, never equalize raw action counts.',
        'sampling': 'Do not duplicate short examples or discard verification transitions to equalize group counts. Existing recurrence-weight proposal remains inactive pending semantic review and loader support.',
        'independence': 'Different task IDs, seeds, delays or parameters alone do not establish independent fault mechanisms. Sensor quality changes observation availability, not physical recovery causality.',
        'split_policy': 'Keep new variants in their existing train family. Original dev42/test42 remain held out; no test-driven scenario generation.',
        'capability_gates': 'Each design condition still needs a materialized private fixture, public goal, independent success checks and a real runtime reachability run. Existing-active-workorder discovery may need a new reader; no capability is implied by this design entry.',
        'collection_gate': 'Diagnose v5 case03 approval/replanning loops and incomplete workorder close before restarting any paid campaign. Freeze a new common protocol and source bundle for new runs.',
        'new_accepted_training_rows': 0, 'formal_protocol_accepted': False, 'sft_started': False,
        'source_sha256': {path: sha(ROOT / path) for path in files}}
    (OUT / 'coverage_plan.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'report': str(OUT / 'coverage_plan.json'), 'proposed_conditions': len(matrix),
                      'accepted_training_rows': 0}, ensure_ascii=False))


if __name__ == '__main__':
    main()
