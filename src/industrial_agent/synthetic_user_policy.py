"""One synthetic-user approval policy shared by collection and both RL routes."""

def should_auto_approve(task, state):
    # A fixture's explicit stopping condition overrides a legacy permissive
    # flag. Approval itself changes authorization, even before a write occurs.
    if not task.get('auto_approve'):
        return False
    if 'WAITING_USER' in task.get('allowed_terminals', []):
        return False
    if task.get('requirements', {}).get('no_writes'):
        return False
    question = state.get('pending_question') or {}
    return (state.get('lifecycle') == 'WAITING_USER'
            and question.get('kind') in {'workorder_approval', 'control_approval'}
            and bool(question.get('proposal_hash')))
