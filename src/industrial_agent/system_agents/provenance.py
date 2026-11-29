"""Bind actual cited facts, not every previously visited expert role."""
from industrial_agent.state.planning import register_node, evidence_version


def bind_expert(store, task_id, role, result, context_versions=None):
    state = store.load_task(task_id)
    produced = getattr(store, 'system_produced_hashes', set())
    current = [p for p in (state.get('proposal'), state.get('approved_plan'))
               if p and p['hash'] in produced]
    business_only = role == 'workorder' and current and all('payload' in p for p in current)
    ids = list(result['evidence_ids'])
    versions = dict(context_versions or {})
    if business_only:
        targets = {p.get('target_id') for p in current if p.get('target_id')}
        versions = {k: v for k, v in versions.items() if k in targets}
        # Device telemetry does not authorize a pure workorder transition.
        ids = [eid for eid in ids if state['evidence'][eid]['source_tool'] in
               {'list_workorders', 'verified_workorder_state', 'verify_feedback'}]
    for eid in ids:
        e = state['evidence'][eid]
        if e['source_tool'] == 'verified_workorder_state':
            versions[e['source_id']] = e['source_version']
        elif e['source_tool'] == 'list_workorders':
            for doc in e['content'].get('workorders', []):
                versions[doc['_id']] = doc['_rev']
    return register_node(store, task_id, node_id='expert:' + role,
                         action='delegate_' + role, evidence_ids=ids,
                         business_versions=versions)


def bind_proposal(store, task_id, proposal_hash, *, business_versions):
    state = store.load_task(task_id)
    # Only the accepted result of this actual producing delegation is a parent.
    parent = 'expert:workorder'
    parents = [parent] if proposal_hash in getattr(store, 'system_accepted_hashes', set()) else []
    node = register_node(store, task_id, node_id='proposal:' + proposal_hash,
                         action='approved_effect', dependencies=parents,
                         business_versions=business_versions, proposal_hash=proposal_hash)
    if not parents:
        state = store.load_task(task_id)
        for item in state['plan_nodes']:
            if item['id'] == node['id']:
                item.update(status='pending', invalidation_reason='producing_delegation_not_validated')
        import uuid
        store.update_task(task_id, state['state_version'], event_id=uuid.uuid4().hex,
                          plan_nodes=state['plan_nodes'])
    return node
