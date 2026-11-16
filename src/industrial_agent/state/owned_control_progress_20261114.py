"""Keep an exact approved plan separate from mutable expert navigation nodes.

Only an acknowledged own control receipt can advance these version references.
External observations use normal invalidation and revoke the original grant.
"""
import copy

from .planning import validate_provenance


def approval_nodes(state, plan):
    nodes=copy.deepcopy(state['plan_nodes'])
    if not state.get('approved_plan') or state['approved_plan']['hash']!=plan['hash']:
        raise ValueError('approval snapshot requires the exact current plan')
    validate_provenance(state,plan['hash'])
    by_id={node['id']:node for node in nodes}
    roots=[node for node in nodes if node.get('proposal_hash')==plan['hash']]
    if len(roots)!=1:raise ValueError('approved plan requires one provenance root')
    root=roots[0];copied={}
    def capture(key):
        if key in copied:return copied[key]['id']
        old=by_id[key];new=copy.deepcopy(old)
        new['id']='approval_snapshot:'+plan['hash']+':'+key
        copied[key]=new
        new['dependencies']=[capture(parent) for parent in old['dependencies']]
        return new['id']
    root['dependencies']=[capture(key) for key in root['dependencies']]
    # Re-proposing the same exact plan before any effect can reuse its hash;
    # retain a single node per snapshot ID on explicit fresh approval.
    unique={node['id']:node for node in nodes}
    unique.update({node['id']:node for node in copied.values()})
    return list(unique.values())


def protected_nodes(store,state,authorized_progress):
    if not authorized_progress or not getattr(store,'owned_control_progress',False):return set()
    plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
    if not plan or grant.get('plan_hash')!=plan['hash'] or grant.get('revoked') is not False or grant.get('goal_version')!=state['goal_version']:
        return set()
    try:validate_provenance(state,plan['hash'])
    except ValueError:return set()  # Never revive an already stale approval.
    prefix='approval_snapshot:'+plan['hash']+':'
    snapshot={node['id'] for node in state['plan_nodes'] if node['id'].startswith(prefix)}
    if not snapshot:return set()
    return snapshot|{node['id'] for node in state['plan_nodes'] if node.get('proposal_hash')==plan['hash']}
