"""Provenance graph, not a scripted recovery policy or a separate truth store."""
import uuid

from industrial_agent.state.store import digest


def evidence_version(e):
    return digest([e['source_version'], e['content_hash']])


def affected_nodes(nodes, roots, mode='local'):
    if mode == 'none':
        return set()
    affected = set(roots)
    if affected and mode == 'full':
        return {n['id'] for n in nodes}
    while True:
        more = {n['id'] for n in nodes if set(n['dependencies']) & affected} - affected
        if not more:
            return affected
        affected |= more


def register_node(store, task_id, *, node_id, action, evidence_ids=(), dependencies=(), business_versions=None, proposal_hash=None, conflicting_versions=False):
    state = store.load_task(task_id)
    evidence_ids = list(evidence_ids)
    if set(evidence_ids) - state['evidence'].keys():
        raise ValueError('missing evidence version; cannot invent provenance')
    nodes = {n['id']:n for n in state['plan_nodes']}
    if set(dependencies) - nodes.keys() or node_id in dependencies:
        raise ValueError('missing or cyclic plan dependency')
    node = {'id':node_id, 'action':action, 'dependencies':list(dependencies),
            'evidence_versions':{eid:evidence_version(state['evidence'][eid]) for eid in evidence_ids},
            'business_versions':business_versions or {}, 'goal_version':state['goal_version'],
            'proposal_hash':proposal_hash, 'status':'ready', 'invalidation_reason':None}
    # Detect longer cycles before committing any new node.
    stale_context=any(key in state['business_versions'] and state['business_versions'][key]!=str(value) for key,value in node['business_versions'].items())
    if any(nodes[parent]['status']=='stale' for parent in dependencies):
        node.update(status='stale',invalidation_reason='parent_still_stale')
    if stale_context:node.update(status='stale',invalidation_reason='business_context_already_changed')
    if conflicting_versions:
        node.update(status='stale',invalidation_reason='conflicting_business_evidence')
    nodes[node_id] = node
    def visit(key, path):
        if key in path:
            raise ValueError('cyclic plan dependency')
        for parent in nodes[key]['dependencies']:
            visit(parent, path | {key})
    for key in nodes:
        visit(key, set())
    store.update_task(task_id, state['state_version'], event_id=uuid.uuid4().hex,
                      event_kind='plan_provenance', plan_nodes=list(nodes.values()))
    return node


def bind_expert(store, task_id, role, result, context_versions=None):
    if getattr(store, 'system_domain_policy', '').startswith('system_goal_agents_'):
        from industrial_agent.system_agents.provenance import bind_expert as bind_system_expert
        return bind_system_expert(store, task_id, role, result, context_versions)
    state = store.load_task(task_id)
    # Explicit graph links preserve unrelated results; no recovery action chosen.
    parents = ['expert:'+r for r in ('monitoring','knowledge')
               if role == 'workorder' and any(n['id']=='expert:'+r for n in state['plan_nodes'])]
    # Cited history remains hash-bound, while a current observation binds the
    # live object guard. Never infer revision order from opaque CouchDB strings
    # or from evidence_ids ordering. An explicit delegation context is a guard,
    # not a value that later evidence may silently replace.
    from .field_dependencies_20261118 import enabled,candidate_report,evidence_guard,OBSERVATIONS
    field_candidate=enabled(store) and candidate_report(role,result,state['evidence'])
    context_versions=dict(context_versions or {})
    if field_candidate and role=='knowledge' and not any(
            state['evidence'][eid]['source_tool'] in OBSERVATIONS for eid in result['evidence_ids']):
        # A manual-only advisory depends on applicability/configuration, not
        # incidental telemetry included in the delegation's navigation.
        context_versions={k:v for k,v in context_versions.items() if not k.endswith(':candidate_observation_fields')}
    observed={key:{str(value)} for key,value in (context_versions or {}).items()}
    for eid in result['evidence_ids']:
        e=state['evidence'][eid]
        if e['source_tool'] in {'sim_read_state','numeric_quality_stats','verified_workorder_state','verify_feedback'}:
            field=evidence_guard(store,e) if field_candidate and e['source_tool'] in OBSERVATIONS else None
            if field:observed.setdefault(field[0],set()).add(field[1])
            else:observed.setdefault(e['source_id'],set()).add(str(e['source_version']))
        if e['source_tool']=='list_workorders':
            for wo in e['content'].get('workorders',[]):
                observed.setdefault(wo['_id'],set()).add(str(wo['_rev']))
    versions={};conflicts=False
    for object_id,candidates in sorted(observed.items()):
        current=state['business_versions'].get(object_id)
        explicit=(context_versions or {}).get(object_id)
        if explicit is not None:
            versions[object_id]=str(explicit)
            conflicts |= len(candidates)>1 and (current is None or str(explicit)!=current)
        elif len(candidates)==1:
            versions[object_id]=next(iter(candidates))
        elif current in candidates:
            versions[object_id]=current
        else:
            # Preserve a deterministic guard for diagnostics, but reject an
            # ambiguous set with no cited current observation even if unknown.
            versions[object_id]=sorted(candidates)[0]
            conflicts=True
    return register_node(store, task_id, node_id='expert:'+role, action='delegate_'+role,
                         evidence_ids=result['evidence_ids'], dependencies=parents,
                         business_versions=versions, conflicting_versions=conflicts)


def bind_proposal(store, task_id, proposal_hash, *, business_versions):
    if getattr(store, 'system_domain_policy', '').startswith('system_goal_agents_'):
        from industrial_agent.system_agents.provenance import bind_proposal as bind_system_proposal
        return bind_system_proposal(store, task_id, proposal_hash, business_versions=business_versions)
    state = store.load_task(task_id)
    parents = [n['id'] for n in state['plan_nodes'] if n['id'].startswith('expert:')]
    return register_node(store, task_id, node_id='proposal:'+proposal_hash, action='approved_effect',
                         dependencies=parents, business_versions=business_versions,
                         proposal_hash=proposal_hash)


def stale_plan(state):
    nodes = {n['id']:n for n in state['plan_nodes']}
    return {'stale_nodes':[n for n in nodes.values() if n['status']=='stale'],
            'reusable_nodes':[n['id'] for n in nodes.values() if n['status']!='stale'],
            'instruction':('Refresh affected expert dependencies or missing evidence first. Then explicitly regenerate '
                           'the current concrete proposal through its proposing expert before requesting fresh approval. '
                           'Refreshing alone does not revive a historical proposal or revoked approval; '
                           'no write or rollback performed.')}


def validate_provenance(state, proposal_hash, *, require_root=False):
    nodes={n['id']:n for n in state['plan_nodes']}
    roots=[n['id'] for n in nodes.values() if n.get('proposal_hash')==proposal_hash]
    if require_root and not roots:raise ValueError('missing proposal provenance')
    def check(key, path):
        if key in path:raise ValueError('cyclic proposal provenance')
        n=nodes[key]
        if n['status'] not in {'ready','applied'} or n.get('goal_version') not in {None,state['goal_version']}:
            raise ValueError('stale proposal dependency: '+key)
        for eid,version in n['evidence_versions'].items():
            if eid not in state['evidence'] or evidence_version(state['evidence'][eid])!=version:
                raise ValueError('stale evidence dependency: '+eid)
        for object_id,version in n['business_versions'].items():
            current=state['business_versions'].get(object_id)
            if current is not None and current!=str(version):raise ValueError('stale business dependency: '+object_id)
        for parent in n['dependencies']:
            if parent not in nodes:raise ValueError('missing proposal dependency: '+parent)
            check(parent,path|{key})
    for root in roots:check(root,set())
    return True


def is_authorized_progress(store,state,content,revision):
    """A read of an already acknowledged own step is not an external change."""
    plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
    if not plan or not grant or grant.get('revoked') or not isinstance(content,dict):return False
    from .owned_time_progress_20261114 import proven_tick_document
    own_tick_doc=proven_tick_document(store,state,content,revision)
    if own_tick_doc is not None:
        # The whole revision chain is tied to acknowledged own state and exact
        # scheduler CAS commits, including pending effects of the same plan.
        # Local operation statuses still require explicit model verification.
        for oid,receipt in own_tick_doc.get('industrial_operations',{}).items():
            op=store.operation(oid)
            if not op or op['payload_hash']!=receipt.get('payload_hash'):return False
        return True
    if getattr(store,'owned_time_progress',False):return False
    candidates=list(reversed(list(state['operations'])))
    if getattr(store,'owned_control_progress',False):
        progress=state.get('plan_progress') or {}
        step_key=plan['hash']+':'+str(progress.get('index'))
        current=[oid for oid in state['operations'] if store.operation(oid)['logical_step_key']==step_key]
        candidates=current or list(reversed(progress.get('operations',[])))[:1]
    for oid in candidates:
        op=store.operation(oid)
        if op['status'] not in {'succeeded','submitted'} or op['target_type']!='device' or not op['logical_step_key'].startswith(plan['hash']+':'):continue
        receipt=__import__('json').loads(op['receipt_json'] or '{}')
        row=store.connection.execute('SELECT observed_rev FROM business_views WHERE object_id=?',(state['asset_id'],)).fetchone()
        phase='after' if op['status']=='succeeded' else 'before'
        if op['status']=='submitted' and receipt.get('execution_status')!='accepted':return False
        expected_configuration=receipt.get(phase+'_configuration_version')
        if op['status']=='succeeded' and receipt.get('before_configuration_version') is not None:
            delta=1 if receipt.get('action')=='sim_set_parameter' else 0
            if expected_configuration!=receipt['before_configuration_version']+delta:return False
        return bool(row and row[0]==str(revision)
                    and expected_configuration==content.get('configuration_version')
                    and receipt.get(phase+'_operating_mode')==content.get('operating_mode'))
    return False


def revoke_stale_approvals(state, *, authorized_progress=False):
    """Revoke only approvals whose CURRENT dependency closure is affected."""
    proposal=state.get('proposal');approval=state.get('approval')
    if proposal and approval:
        try:
            validate_provenance(state,proposal['hash'])
            revision=state['business_versions'].get(proposal.get('target_id'))
            if proposal.get('expected_rev') is not None and revision is not None and revision!=proposal['expected_rev']:
                raise ValueError('proposal business version changed')
        except ValueError:approval['revoked']=True
    plan=state.get('approved_plan');grant=state.get('plan_approval')
    if plan and grant and not authorized_progress:
        try:
            validate_provenance(state,plan['hash'])
            revision=state['business_versions'].get(plan['asset_id'])
            expected=(state.get('plan_progress') or {}).get('expected_rev',plan['initial_rev'])
            if revision is not None and revision!=expected:raise ValueError('plan business version changed')
        except ValueError:grant['revoked']=True
