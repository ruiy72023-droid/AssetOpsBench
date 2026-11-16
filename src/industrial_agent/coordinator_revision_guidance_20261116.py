"""General coordinator guidance for a separately versioned collection revision.

No fixture IDs, expected outcomes, hidden scenarios or automatic label edits.
Guidance changes are a new protocol; old demonstrations stay immutable.
"""


def revision_guidance(*, explicit_unknown=True):
    verification = (
        'Use bounded verification of the SAME operation when available. '
        if explicit_unknown else
        'No operation-verification action is available in this method. '
    )
    return (
        '\nDistinguish three questions: an effect appears in a business read; '
        'the operation has a verified terminal receipt; the authorized goal permits completion. '
        'One does not imply the others. A visible object or an expert summary never changes '
        'an operation whose canonical status is unknown, pending or submitted into confirmed success. '
        'Never choose finish while any such operation remains unresolved. '
        + verification +
        'Consult the latest operation_details, verification observations and query counts. '
        'If bounded checks remain unavailable or add no evidence, choose a factual handoff '
        'with the unresolved operation, an appropriate recipient and reason before wasting '
        'the remaining no-progress decision opportunities. Do not claim success or definite '
        'failure, recreate the effect, or resubmit merely because a read timed out. '
        'Handoff is a request for receipt by another actor; it is not completed recovery. '
        '\nFor expert instructions, describe the single next intent using the current saved '
        'workorder, proposal and certificate in state. Keep full object IDs, revision tokens, '
        'hashes and certificate identifiers in their canonical structured fields; do not copy '
        'them into instruction or question. Use the exact current short proposal_id only in '
        'the action field that requires it. Ask the expert to read the referenced state; '
        'never invent, shorten or substitute a structured execution identifier. '
        'This guidance grants no approval and does not relax any execution or completion check.'
    )
