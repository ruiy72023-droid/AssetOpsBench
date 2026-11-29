"""Versioned public evidence, local invalidation, and resumable interaction."""
import json
import uuid

from industrial_agent.audit import stamp
from industrial_agent.schemas import Evidence,ExpertResult,Handoff
from .store import Conflict,digest
from .planning import affected_nodes,bind_expert,bind_proposal,is_authorized_progress,revoke_stale_approvals


def record_evidence(store,task_id,tool,source_id,source_version,content,*,unit=None,quality='valid',applicability=None,observed_at=None,observation=None):
    state=store.load_task(task_id)
    authorized_progress=is_authorized_progress(store,state,observation if observation is not None else content,source_version) if tool in {'sim_read_state','numeric_quality_stats','scheduler_feedback'} else False
    from .owned_control_progress_20261114 import protected_nodes
    protected=protected_nodes(store,state,authorized_progress)
    from .field_dependencies_20261118 import enabled,OBSERVATIONS,decision_guard,guard_key,save_guard,applicability_key,applicability_guard
    fields_policy=enabled(store)
    actual_observation=observation if observation is not None else content
    field_guard=decision_guard(actual_observation) if fields_policy and tool in OBSERVATIONS else None
    # Reject contradictory revisions/reset clocks instead of declaring old
    # candidate guards compatible with an unexplained reset.
    if field_guard is not None:
        previous=next((e for e in state['evidence'].values()
            if e['source_tool']=='sim_read_state' and e['source_id']==source_id
            and e['source_version']==state['business_versions'].get(source_id)),None)
        if previous:
            prior=previous['content']
            if actual_observation['simulation_time']<prior['simulation_time']:
                raise Conflict('observation clock regressed; new run or explicit reset review required')
            if str(source_version)==previous['source_version'] and actual_observation!=prior:
                raise Conflict('same device revision has conflicting content')
    field_changed=(field_guard is not None and state['business_versions'].get(guard_key(source_id)) not in {None,field_guard})
    observed={}
    if field_guard is not None and actual_observation.get('asset_id')==source_id and str(actual_observation.get('_rev'))==str(source_version):
        observed[guard_key(source_id)]=field_guard
        observed[applicability_key(source_id)]=applicability_guard(actual_observation)
    if tool in {'sim_read_state','numeric_quality_stats','scheduler_feedback'}:
        observed[source_id]=str(source_version)
        if tool in {'sim_read_state','scheduler_feedback'} and isinstance(content,dict) and 'configuration_version' in content:
            observed[source_id+':configuration']=str(content['configuration_version'])
    if tool=='list_workorders':
        observed.update({w['_id']:w['_rev'] for w in content.get('workorders',[])})
    if tool=='verified_workorder_state':
        observed[source_id]=str(source_version)
    for key,value in observed.items():
        if state['business_versions'].get(key)!=value:business_changed(store,task_id,key,value,authorized_progress=authorized_progress,protected=protected)
    state=store.load_task(task_id)
    identity=[state['asset_id'],tool,source_id]
    if fields_policy and tool in OBSERVATIONS:
        identity.extend([str(source_version),digest(content)])
    if tool=='search_fault_docs' and isinstance(content,dict):
        from .evidence_content import source_content
        content=source_content(content)
    evidence_id='e_'+digest(identity)[:24]
    semantic_content=content
    e=Evidence(id=evidence_id,asset_id=state['asset_id'],source_tool=tool,source_id=source_id,source_version=str(source_version),
        observed_at=str(observed_at if observed_at is not None else stamp()),retrieved_at=stamp(),unit=unit,quality=quality,
        applicability=applicability or {},content_hash=digest(semantic_content),content=content).model_dump()
    if field_changed:
        prior_observations={key for key,value in state['evidence'].items() if value['source_tool'] in OBSERVATIONS and value['source_id']==source_id}
        for hypothesis in state['hypotheses']:
            if prior_observations.intersection(hypothesis['support_ids']+hypothesis['contradict_ids']):hypothesis['status']='stale'
    old=state['evidence'].get(evidence_id)
    if tool=='search_fault_docs' and old is not None:
        if old['content_hash']==e['content_hash'] and old['source_version']==e['source_version']:
            if old['content']!=e['content']:
                raise Conflict('immutable source evidence identity collision')
            e=old  # Same version keeps its exact record; queries have separate retrieval events.
    if tool in {'search_fault_docs', 'search_fault_docs_result'}:
        from .evidence_content import archive_source_evidence
        e=archive_source_evidence(store,task_id,e)
    state['evidence'][evidence_id]=e
    changed=old is not None and (old['content_hash']!=e['content_hash'] or old['source_version']!=e['source_version'])
    if changed:
        mode=getattr(store,'dependency_mode','local')
        for h in state['hypotheses']:
            if mode=='full' or mode!='none' and evidence_id in h['support_ids']+h['contradict_ids']:h['status']='stale'
        stale=set()
        for node in state['plan_nodes']:
            if evidence_id in node['evidence_versions']:
                if node['id'] in protected:
                    from .planning import evidence_version
                    node['evidence_versions'][evidence_id]=evidence_version(e)
                else:stale.add(node['id'])
        if mode=='full':stale={n['id'] for n in state['plan_nodes'] if n['id'] not in protected}
        stale=affected_nodes(state['plan_nodes'],stale,mode)
        for n in state['plan_nodes']:
            if n['id'] in stale:n.update(status='stale',invalidation_reason='dependency_changed')
        if stale:revoke_stale_approvals(state,authorized_progress=authorized_progress)
    store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,evidence=state['evidence'],hypotheses=state['hypotheses'],
        plan_nodes=state['plan_nodes'],approval=state['approval'],plan_approval=state['plan_approval'])
    if fields_policy and tool in OBSERVATIONS:
        save_guard(store,e,actual_observation)
    return e


def merge_expert(store,task_id,role,result,expected_version,context_versions=None,*,produced_proposal_hashes=()):
    state=store.load_task(task_id);r=ExpertResult.model_validate(result)
    if expected_version!=state['state_version']:raise Conflict('stale expert handoff')
    if r.asset_id!=state['asset_id'] or set(r.evidence_ids)-state['evidence'].keys():raise ValueError('wrong asset or fabricated evidence')
    for h in r.hypotheses:
        if h.status=='verified_synthetic':
            supported=False
            for key in h.support_ids:
                e=state['evidence'].get(key,{})
                from .inspection_facts import checked_inspection
                fact=checked_inspection(store,state,e)
                if fact and h.verification_code is not None and h.verification_code==fact['verification_code']:
                    # The typed code is the machine assertion; free prose is
                    # interpretation. Persist the actual canonical fact only.
                    supported=True
                    h.claim=fact['claim']
            if not supported:
                raise ValueError('verified_synthetic requires a current-task applied condenser inspection receipt and matching verification_code; other claims remain candidates')
    results=state['expert_results'];results[role]=r.model_dump()
    hypotheses={h['id']:h for h in state['hypotheses']}
    hypotheses.update({h.id:h.model_dump() for h in r.hypotheses})
    hypotheses=list(hypotheses.values())
    store.update_task(task_id,expected_version,event_id=uuid.uuid4().hex,expert_results=results,hypotheses=hypotheses)
    bind_expert(store,task_id,role,r.model_dump(),context_versions)
    # A proposal produced inside this delegation initially sees the PREVIOUS
    # expert result. Bind it to the accepted result of its actual producing
    # delegation, preserving its original business/goal versions. Merely
    # refreshing an expert must never revive historical proposals.
    state=store.load_task(task_id)
    current={p['hash'] for p in (state.get('proposal'),state.get('approved_plan')) if p}
    for node in list(state['plan_nodes']):
        key=node.get('proposal_hash')
        if key in produced_proposal_hashes and key in current and node['goal_version']==state['goal_version']:
            bind_proposal(store,task_id,key,business_versions=node['business_versions'])
    return store.load_task(task_id)


def wait_for_user(store,task_id,question,*,kind='clarification',proposal_hash=None):
    state=store.load_task(task_id)
    q={'id':'q_'+digest([task_id,question,proposal_hash])[:24],'question':question,'kind':kind,'proposal_hash':proposal_hash,'answered':False}
    previous=state.get('pending_question') or {}
    grant=state.get('plan_approval') or {}
    # A revoked, replaced or cleared grant requires fresh consent even if a
    # previous plan is restored and the question text/hash are identical.
    if (kind=='control_approval' and state['lifecycle']=='RUNNING'
            and (not grant or grant.get('revoked') is True or grant.get('plan_hash')!=proposal_hash)
            and previous.get('answered') is True and previous.get('proposal_hash')==proposal_hash):
        q['id']='q_'+digest([task_id,question,proposal_hash,'fresh_authorization',state['state_version']])[:24]
    if state['pending_question'] and state['pending_question']['id']==q['id'] and state['pending_question'].get('answered'):
        raise ValueError('question already answered; use saved answer')
    return store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,lifecycle='WAITING_USER',pending_question=q)


def user_message(store,task_id,text,*,new_goal=None,new_permissions=None,cancel=False,event_id=None):
    state=store.load_task(task_id);fields={'messages':state['messages']+[{'role':'user','content':text,'at':stamp()}],'outcome':None}
    if cancel:fields.update(lifecycle='CANCELLED',approval=None,plan_approval=None)
    else:fields['lifecycle']='RUNNING'
    if state['pending_question']:
        q=state['pending_question'];q.update(answered=True,answer=text);fields['pending_question']=q
    if new_goal is not None or new_permissions is not None:
        for node in state['plan_nodes']:node.update(status='stale',invalidation_reason='goal_or_permission_changed')
        for hypothesis in state['hypotheses']:hypothesis['status']='stale'
        fields.update(goal=new_goal if new_goal is not None else state['goal'],goal_version=state['goal_version']+1,
            permissions=new_permissions if new_permissions is not None else state['permissions'],
            proposal=None,approval=None,approved_plan=None,plan_approval=None,plan_progress=None,
            expert_results={},plan_nodes=state['plan_nodes'],hypotheses=state['hypotheses'])
    return store.update_task(task_id,state['state_version'],event_id=event_id or uuid.uuid4().hex,**fields)


def handoff(store,task_id,reason,questions,*,recipient='simulation_maintenance_engineer'):
    state=store.load_task(task_id)
    package=Handoff(handoff_id='handoff_'+uuid.uuid4().hex,reason_code=reason,recipient_role=recipient,questions=questions,
        evidence_ids=list(state['evidence']),operation_ids=list(state['operations']),barrier_scope=[state['asset_id']],resume_conditions=questions)
    return store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,lifecycle='HANDOFF_PENDING',handoff=package.model_dump())


def business_changed(store,task_id,object_id,new_revision,*,authorized_progress=False,protected=()):
    state=store.load_task(task_id);nodes=state['plan_nodes'];affected=set()
    versions=state['business_versions']
    if versions.get(object_id)==str(new_revision):return state
    previously_observed=object_id in versions;versions[object_id]=str(new_revision)
    for node in nodes:
        expected=node['business_versions'].get(object_id)
        if expected is not None and expected!=new_revision:
            if node['id'] in protected:node['business_versions'][object_id]=str(new_revision)
            else:affected.add(node['id'])
    if previously_observed and getattr(store,'dependency_mode','local')=='full':affected={n['id'] for n in nodes if n['id'] not in protected}
    affected=affected_nodes(nodes,affected,getattr(store,'dependency_mode','local'))
    for node in nodes:
        if node['id'] in affected:node.update(status='stale',invalidation_reason='business_revision_changed')
    revoke_stale_approvals(state,authorized_progress=authorized_progress)
    return store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,plan_nodes=nodes,approval=state['approval'],plan_approval=state['plan_approval'],business_versions=versions)


def receive_handoff(store,task_id,handoff_id,*,synthetic_receipt):
    state=store.load_task(task_id);package=state['handoff']
    receipt_id=synthetic_receipt.get('receipt_id') if isinstance(synthetic_receipt,dict) else None
    if (not package or package['handoff_id']!=handoff_id or not isinstance(synthetic_receipt,dict)
            or synthetic_receipt.get('synthetic') is not True or not isinstance(receipt_id,str) or not receipt_id.strip()):
        raise ValueError('correlated explicitly synthetic receipt with nonempty string ID required')
    if package.get('status')=='received':
        if package.get('receipt_id')==receipt_id:return state
        raise ValueError('handoff already received with a different or unrecorded receipt ID')
    if package.get('status')!='pending':raise ValueError('handoff is not awaiting receipt')
    package['status']='received';package['receipt_id']=receipt_id
    return store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,lifecycle='HANDED_OFF',handoff=package)
