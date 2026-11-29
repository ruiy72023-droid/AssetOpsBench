"""Derive the current task's next business transition from applied effects."""
from industrial_agent.state.store import Conflict, digest
from industrial_agent.workorder_delegation import WORKORDER_NEXT_TRANSITION
from .completion import verified_workorder_receipts
from .contracts import ToolContractError

PREDECESSOR = {
    'WAPPR': 'create_workorder',
    'APPR': 'approve_workorder',
    'INPRG': 'start_workorder',
}


def matches_draft(row, proposal):
    payload = proposal['payload']
    return (proposal['target_id'] == row['workorder_id'] and proposal['expected_rev'] == row['revision']
            and payload['asset_id'] == row['asset_id'] and payload['action'] == row['transition']
            and (row['transition'] != 'close_workorder'
                 or payload['arguments'].get('certificate_id') in row['certificate_ids']))


def transitions_for_task(rt, task, workorders, certificates):
    if rt.spec['kind'] not in {'maintenance', 'workorder'}:
        return []
    receipts = {}
    actions = {'create_workorder', *WORKORDER_NEXT_TRANSITION.values()}
    for op, payload, receipt in verified_workorder_receipts(rt, task, actions, current_goal=False):
        receipts.setdefault(op['target_id'], {})[payload['action']] = receipt
    owned = {identity for identity, history in receipts.items() if 'create_workorder' in history}
    by_id = {doc['_id']: doc for doc in workorders}
    for identity in owned:
        doc = by_id.get(identity)
        if not doc or any(doc.get('industrial_operations', {}).get(receipt['operation_id']) != receipt
                          for receipt in receipts[identity].values()):
            raise Conflict('current task workorder disagrees with the verified operation ledger: ' + identity)

    unsettled = any(status in {'pending', 'submitted', 'unknown'} for status in task['operations'].values())

    def build(identity, action, status=None, revision=None):
        history = receipts.get(identity, {})
        missing = []
        if unsettled:
            missing.append('unresolved_operations')
        predecessor = PREDECESSOR.get(status)
        if predecessor and (predecessor not in history or history[predecessor]['result_status'] != status):
            missing.append('verified_' + predecessor + '_receipt')
        ids = list(certificates) if action == 'close_workorder' else []
        if action == 'close_workorder' and not ids:
            missing.append('valid_recovery_certificate')
        return {'workorder_id': identity, 'asset_id': task['asset_id'], 'goal_version': task['goal_version'],
                'revision': revision, 'status': status, 'transition': action,
                'prerequisites': [*([predecessor + '_receipt'] if predecessor else ['no_task_workorder']),
                                  *(['valid_recovery_certificate'] if action == 'close_workorder' else [])],
                'missing_prerequisites': missing, 'certificate_ids': ids,
                'receipt_refs': [{'kind': 'operation', 'identity': receipt['operation_id']}
                                 for receipt in history.values()],
                'draft_refs': [], 'ready_proposal_refs': []}

    if not owned and 'create_workorder' in task['permissions']:
        return [build(None, 'create_workorder')]
    if rt.spec['kind'] == 'workorder':
        return []
    return [build(doc['_id'], action, doc['status'], doc['_rev'])
            for doc in workorders if doc['_id'] in owned
            if (action := WORKORDER_NEXT_TRANSITION.get(doc['status'])) in task['permissions']]


def require_current_draft(snapshot, proposal):
    if proposal['hash'] != digest({key: value for key, value in proposal.items() if key != 'hash'}):
        raise Conflict('workorder draft hash differs from its persisted contents')
    row = next((item for item in snapshot['workorder_transitions']
                if item['workorder_id'] == proposal['target_id']), None)
    if row is None or row['missing_prerequisites'] or not matches_draft(row, proposal):
        raise ToolContractError('WORKORDER_TRANSITION_CHANGED',
            'Read the current workorder transition and prerequisites before submitting a draft.',
            current_transition=row, workorder_transitions=snapshot['workorder_transitions'])
    return row
