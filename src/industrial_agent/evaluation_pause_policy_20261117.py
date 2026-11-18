"""Pause a new campaign for diagnosis without changing any task score."""

POLICY = {
    'version': 'quality_pause_v2',
    'consecutive_complete_quality_failures': 2,
    'same_recorded_blocker_occurrences': 2,
    'interrupted_and_infrastructure_results_are_not_quality_failures': True,
    'no_automatic_replay_or_score_changes': True,
}


def apply_execution_boundary(result, outcome):
    """Preserve scores while carrying runtime stops to the campaign boundary."""
    updated = dict(result)
    reasons = list(result.get('stop_reasons', []))
    outcome = outcome or {}
    known_model_cap = (result.get('known_output_length_quality_failure') and
                       outcome.get('error') == 'bounded pilot stops on model error')
    if outcome.get('error_kind') == 'SpendingBlocked' and not known_model_cap:
        interrupted = outcome.get('error') == 'operator stop requested before next API reservation'
        updated['interrupted'] = interrupted
        updated['execution_disposition'] = 'user_interrupted' if interrupted else 'engineering_blocked'
        reason = 'operator_requested_stop' if interrupted else 'runtime_spending_gate_blocked'
        if reason not in reasons:
            reasons.append(reason)
    if outcome.get('source')=='automatic_exact_executor' and outcome.get('error_kind'):
        updated['execution_disposition']='engineering_blocked'
        if 'automatic_approved_execution_blocked' not in reasons:reasons.append('automatic_approved_execution_blocked')
    updated['stop_reasons'] = reasons
    return updated


def decide(records):
    """Records contain the untouched score and public runtime outcome only.

    A repeated error kind is a reason to investigate, not a causal diagnosis.
    Do not infer a knowledge failure from a phase that requires later execution.
    """
    streak = 0
    blockers = {}
    for record in records:
        result = apply_execution_boundary(record['result'], record.get('outcome'))
        error_needs_investigation = (result.get('error') and
                                    not result.get('known_output_length_quality_failure'))
        if (record.get('interrupted') or error_needs_investigation or
                result.get('inflight') or result.get('stop_reasons')):
            streak = 0
            continue
        if result['success']:
            streak = 0
            continue
        streak += 1
        kind = (record.get('outcome') or {}).get('error_kind')
        if kind:
            blockers.setdefault(kind, []).append(result['task_id'])
        if streak >= POLICY['consecutive_complete_quality_failures']:
            return {'pause': True, 'reason': 'consecutive_complete_quality_failures',
                    'after_task': result['task_id'], 'streak': streak,
                    'policy': POLICY.copy()}
        if kind and len(blockers[kind]) >= POLICY['same_recorded_blocker_occurrences']:
            return {'pause': True, 'reason': 'repeated_recorded_blocker',
                    'blocker_kind': kind, 'task_ids': blockers[kind],
                    'after_task': result['task_id'], 'policy': POLICY.copy()}
    return {'pause': False, 'policy': POLICY.copy()}
