"""One receipt identity for application registration and explicit model reads."""
import json
from .store import Conflict, digest


def checked_inspection(store, state, evidence):
    receipt = evidence.get('content', {})
    op = store.operation(receipt.get('operation_id', '')) if isinstance(receipt, dict) else None
    return inspection_fact(state, evidence, op)


def inspection_fact(state, evidence, op):
    """Pure validation shared by live admission and independent raw-state scoring."""
    if evidence.get('source_tool') != 'sim_get_operation' or evidence.get('asset_id') != state['asset_id']:
        return None
    receipt = evidence.get('content', {})
    if not isinstance(receipt, dict):
        return None
    if not op or op['task_id'] != state['task_id'] or op['status'] != 'succeeded':
        return None
    finding = receipt.get('inspection_result') or {}
    if (receipt.get('asset_id') != state['asset_id'] or receipt.get('target_id') != state['asset_id']
            or receipt.get('action') != 'sim_inspect' or receipt.get('arguments') != {'inspection': 'condenser'}
            or receipt.get('execution_status') != 'applied'
            or receipt.get('payload_hash') != op['payload_hash']
            or receipt != json.loads(op['receipt_json'] or '{}')
            or evidence.get('source_id') != receipt['operation_id']
            or evidence.get('source_version') != str(receipt.get('after_version'))
            or evidence.get('content_hash') != digest(receipt)
            or finding.get('verification_standard') != 'project_inspection_v1'):
        return None
    return {'operation_id': receipt['operation_id'], 'asset_id': state['asset_id'],
            'verification_code': finding['finding_code'], 'claim': finding['verified_claim'],
            'inspection_version': evidence['source_version'], 'evidence_id': evidence['id']}


def register_receipt(store, task_id, receipt):
    from .protocol import record_evidence
    state = store.load_task(task_id)
    op = store.operation(receipt.get('operation_id', ''))
    if (not op or op['task_id'] != task_id or op['status'] != 'succeeded'
            or receipt.get('asset_id') != state['asset_id']
            or receipt != json.loads(op['receipt_json'] or '{}')):
        raise Conflict('receipt is not the verified current-task operation')
    existing = next((e for e in state['evidence'].values()
                     if e['source_tool'] == 'sim_get_operation' and e['source_id'] == receipt['operation_id']), None)
    if existing:
        if existing['content_hash'] != digest(receipt):
            raise Conflict('same operation has conflicting receipt evidence')
        return existing
    return record_evidence(store, task_id, 'sim_get_operation', receipt['operation_id'],
                           str(receipt.get('after_version', receipt.get('before_version'))), receipt)


def latest_cleaning_basis(state, operations, configuration_version):
    """Current actual inspection support, shared by live admission and scoring.

    Callers pass operations in execution order. A later null/negative finding
    supersedes an earlier positive inspection; public parameter observations
    never establish fouling.
    """
    latest = next((op for op in reversed(operations) if op['status'] == 'succeeded'
                   and json.loads(op['receipt_json'] or '{}').get('action') == 'sim_inspect'), None)
    if latest is None:
        return None
    receipt = json.loads(latest['receipt_json'])
    if receipt.get('after_configuration_version') != configuration_version:
        return None
    evidence = next((e for e in state['evidence'].values() if e['source_tool'] == 'sim_get_operation'
                     and e['source_id'] == latest['operation_id']), {})
    fact = inspection_fact(state, evidence, latest)
    if fact and fact['verification_code'] in {'SYN_CONDENSER_FOULING', 'SYN_CONDENSER_OBSTRUCTION', 'SYN_PARTIAL_FOULING'}:
        return fact
    return None
