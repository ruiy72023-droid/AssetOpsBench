"""Model-visible recovery guidance; admission remains enforced by the gateway."""
import json

RECOVERY_GUIDANCE = (
    'For a failed operation with trusted verification_evidence.terminal_no_effect=true, '
    'choose retry_operation with the SAME operation_id when the goal still requires it; '
    'the gateway must recheck approval, permissions, revision and retry budget. '
    'Do not create a replacement operation or proposal to repeat that write. '
    'Timeout, a missing receipt or 404 alone is not terminal-no-effect proof. '
    'If proposal provenance is stale, refresh affected expert dependencies first, then '
    'delegate workorder to call propose_workorder (workorder) or propose_control_plan (control) again with the current target, revision '
    'and payload before requesting fresh approval. A refresh alone does not revive a '
    'historical proposal or revoked approval. Reuse an approved exact proposal only '
    'while its provenance and approval remain valid. '
)


def verification_limit_message(operation):
    evidence = json.loads(operation.get('verification_json') or '{}')
    status = operation['status']
    prefix = f'Configured verification query limit reached; persisted operation status={status}. '
    if status == 'failed' and evidence.get('terminal_no_effect'):
        return prefix + ('Trusted terminal-no-effect evidence is retained. If the goal still requires '
                         'this write, choose retry_operation with the same operation_id; the gateway '
                         'will recheck current authorization, revision and retry budget. '
                         'Do not create a duplicate write.')
    if status == 'succeeded':
        return prefix + 'Use the persisted receipt; do not repeat this write.'
    return prefix + ('No trusted terminal-no-effect retry proof is available; do not blindly repeat. '
                     'Choose waiting, justified handoff or another legal action based on current evidence.')
