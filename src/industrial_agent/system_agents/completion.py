"""Verify current maintenance results using task and business records."""
import json
import re

from industrial_agent.state.store import Conflict, digest


def public_target_gap(state, device):
    target = re.search(r'temperature_setpoint\s*=\s*(-?\d+(?:\.\d+)?)', state['goal'])
    if target is not None:
        actual = device['parameters']['temperature_setpoint']
        expected = float(target.group(1))
        if actual != expected:
            return {'condition': 'public_temperature_target', 'actual': actual, 'target': expected}
    return None


def verified_workorder_receipts(rt, state, actions, *, current_goal=True):
    """Yield successful operations admitted under an exact grant for this goal."""
    rows = rt.store.connection.execute(
        "SELECT o.*, e.payload_json AS preparation FROM operations o LEFT JOIN task_events e "
        "ON e.task_id=o.task_id AND e.event_id=o.operation_id || ':prepared' "
        "WHERE o.task_id=? AND o.target_type='workorder' AND o.status='succeeded' ORDER BY o.rowid",
        (state['task_id'],))
    for op in rows:
        payload = json.loads(op['payload_json'])
        if payload['action'] not in actions:
            continue
        receipt = json.loads(op['receipt_json'] or '{}')
        expected = {'operation_id': op['operation_id'], 'target_id': op['target_id'],
                    'asset_id': state['asset_id'], 'payload_hash': op['payload_hash'],
                    'action': payload['action'], 'before_rev': op['expected_rev'],
                    'execution_status': 'applied'}
        if (payload['asset_id'] != state['asset_id'] or digest(payload) != op['payload_hash']
                or any(receipt.get(key) != value for key, value in expected.items())
                or json.loads(op['verification_json'] or '{}').get('error_kind')):
            raise Conflict('successful workorder operation has inconsistent receipt: ' + op['operation_id'])
        if not op['preparation']:
            raise Conflict('missing workorder admission event: ' + op['operation_id'])
        prepared = json.loads(op['preparation'])['snapshot']
        proposal = prepared.get('proposal') or {}
        grant = prepared.get('approval') or {}
        if (not op['approval_id'] or grant.get('id') != op['approval_id'] or grant.get('revoked')
                or proposal.get('id') != op['proposal_id'] or proposal.get('version') != op['proposal_version']
                or proposal.get('expected_rev') != op['expected_rev'] or proposal.get('payload') != payload
                or (proposal.get('target_id') is not None and proposal['target_id'] != op['target_id'])
                or proposal.get('hash') != digest({k: v for k, v in proposal.items() if k != 'hash'})
                or grant.get('proposal_hash') != proposal.get('hash')
                or grant.get('proposal_id') != op['proposal_id']
                or grant.get('proposal_version') != op['proposal_version']
                or grant.get('goal_version') != prepared['goal_version']
                or payload['action'] not in grant.get('allowed_effects', [])):
            raise Conflict('successful workorder operation lacks its exact grant: ' + op['operation_id'])
        if not current_goal or (grant['goal_version'] == state['goal_version'] and payload['action'] in state['permissions']):
            yield op, payload, receipt


def valid_recovery_certificates(rt, state, *, require_active=True):
    verifier = rt.wo.completion_verifier
    valid = {}
    for cid in state['completion_certificates']:
        try:
            valid[cid] = verifier.validate(cid, state['asset_id'], task_id=state['task_id'],
                                           require_active=require_active)
        except Conflict:
            raise
        except ValueError:
            continue
    return valid


def maintenance_completion(rt, state, device=None):
    question = state['pending_question'] or {}
    if (question and not question.get('answered')) or state['lifecycle'] != 'RUNNING':
        return [{'condition': 'task_not_ready_to_finish', 'lifecycle': state['lifecycle']}], None
    pending = [oid for oid, status in state['operations'].items()
               if status in {'unknown', 'pending', 'submitted'}]
    if pending:
        return [{'condition': 'unresolved_operations', 'operation_ids': pending}], None

    device = device if device is not None else rt.sim.public_state(state['asset_id'])
    target_gap = public_target_gap(state, device)
    missing = [target_gap] if target_gap else []
    valid = valid_recovery_certificates(rt, state)
    if not valid:
        missing.append({'condition': 'valid_recovery_certificate', 'present': False})

    proof = None
    for op, payload, receipt in verified_workorder_receipts(rt, state, {'close_workorder'}):
        workorder = rt.wo.read(op['target_id'])
        if (not workorder or workorder.get('_id') != op['target_id']
                or workorder.get('assetnum') != state['asset_id'] or workorder.get('status') != 'COMP'
                or receipt.get('result_status') != 'COMP'
                or workorder.get('industrial_operations', {}).get(op['operation_id']) != receipt):
            raise Conflict('current workorder disagrees with the verified close receipt: ' + op['target_id'])
        cid = payload['arguments']['certificate_id']
        certificate = workorder.get('completion_evidence')
        if (certificate != state['completion_certificates'].get(cid) or not certificate
                or certificate.get('task_id') != state['task_id']):
            raise Conflict('workorder recovery evidence disagrees with the close certificate: ' + op['target_id'])
        if cid in valid:
            proof = {'workorder_id': op['target_id'], 'workorder_revision': workorder['_rev'],
                     'operation_id': op['operation_id'], 'action': 'close_workorder',
                     'certificate_id': cid, 'device_revision': device['_rev']}
            break
    if proof is None:
        missing.append({'condition': 'verified_workorder_close', 'present': False})
    return missing, proof if not missing else None
