"""Readable decision contracts; these hints never grant permission or revive state."""
from jsonschema import ValidationError as JsonSchemaError
from pydantic import ValidationError as ModelError

from .state.planning import validate_provenance


def compact_error(error):
    if isinstance(error, JsonSchemaError):
        # For discriminated tool payloads, explain the selected action's
        # violation rather than errors from unrelated oneOf branches. This
        # only formats feedback; validation and the proposed arguments stay
        # unchanged.
        if error.validator == 'oneOf' and isinstance(error.instance, dict):
            action=error.instance.get('action')
            branches=error.schema.get('oneOf',[])
            matched=[i for i,b in enumerate(branches)
                     if b.get('properties',{}).get('action',{}).get('const')==action and action is not None]
            if len(matched)==1:
                details=[e for e in error.context if e.schema_path and e.schema_path[0]==matched[0]]
                if details:
                    return '; '.join(compact_error(e) for e in details[:3])[:700]
        path='.'.join(map(str,error.absolute_path)) or '<root>'
        if error.validator == 'maxLength':
            message=f'Invalid {path}: maximum {error.validator_value} characters, received {len(error.instance)}.'
        elif error.validator == 'type':
            message=f'Invalid {path}: expected JSON type {error.validator_value}, received {type(error.instance).__name__}. Use the published tool schema.'
            if error.validator_value=='null':message+=' JSON null has no quotes; a string containing null is invalid. Omit the field when it is optional.'
        else:
            message=f'Invalid {path}: schema constraint {error.validator} failed (received {type(error.instance).__name__}). Use the published tool schema.'
        if path=='summary':message+=' Submit a short navigation summary; retain full facts and citations in evidence_ids and typed records.'
        return message
    if isinstance(error, ModelError):
        issues=error.errors(include_input=False,include_url=False)
        return 'Invalid structured result: '+'; '.join('.'.join(map(str,e['loc']))+': '+e['type'] for e in issues[:4])
    return str(error)[:700]


def approval_options(state):
    options=[]
    objects=[('control_plan',state.get('approved_plan'),'control'),
             ((state.get('proposal') or {}).get('id'),state.get('proposal'),'workorder')]
    for identifier,candidate,kind in objects:
        if not candidate:continue
        if kind=='workorder' and candidate.get('payload',{}).get('action','').startswith('sim_'):continue
        issue=None
        try:validate_provenance(state,candidate['hash'],require_root=True)
        except ValueError as error:issue=compact_error(error)
        grant=state.get('plan_approval' if kind=='control' else 'approval') or {}
        approved=(grant.get('plan_hash' if kind=='control' else 'proposal_hash')==candidate['hash'] and not grant.get('revoked',False)
                  and grant.get('goal_version')==state['goal_version'])
        if kind=='control' and not approved:
            known=state.get('business_versions',{}).get(candidate['asset_id'])
            if known is not None and known!=candidate['initial_rev']:issue='Control plan revision differs from the latest observed device revision.'
        options.append({'proposal_id':identifier,'proposal_hash':candidate['hash'],'kind':kind,
                        'status':'stale' if issue else 'already_approved' if approved else 'ready_for_approval',
                        'issue':issue,'recovery':stale_proposal_hint(state,candidate['hash'],kind) if issue else None})
    return options


def stale_proposal_hint(state,proposal_hash,kind):
    nodes={n['id']:n for n in state.get('plan_nodes',[])};visited=set();roles=set()
    def visit(key):
        if key in visited or key not in nodes:return
        visited.add(key);node=nodes[key]
        source_key=key.split(':',2)[2] if key.startswith('approval_snapshot:') else key
        if source_key.startswith('expert:') and node['status']=='stale':roles.add(source_key.split(':',1)[1])
        for parent in node.get('dependencies',[]):visit(parent)
    visit('proposal:'+proposal_hash)
    if roles:
        instruction='Only these expert nodes are marked stale in this dependency closure: '+', '.join(sorted(roles))+'. '
        if not roles.intersection({'monitoring','knowledge'}):
            instruction+='Monitoring/knowledge are not marked stale here; do not refresh them solely for this proposal error. '
    else:
        instruction='No stale expert node is identified in this closure; check the concrete proposal business/goal binding. '
    return {'refresh_experts':sorted(roles),'next':instruction+
        'A new current '+('propose_control_plan' if kind=='control' else 'propose_workorder')+
        ' and its producing expert result are required before fresh approval. Refreshing a report alone does not revive this proposal or an old approval. Do not repeat approval on the stale proposal.'}


def coordinator_action_schema(base,options):
    import copy
    schema=copy.deepcopy(base)
    schema.setdefault('allOf',[]).append({'if':{'properties':{'action':{'const':'delegate_workorder'}},'required':['action']}, 'then':{'properties':{'workorder_intent':{'type':'string','enum':['read_or_propose','execute_workorder','execute_control_plan']}},'required':['workorder_intent']}})
    schema['allOf'].append({'if':{'properties':{'action':{'const':'delegate_workorder'},
        'workorder_intent':{'const':'execute_control_plan'}},'required':['action','workorder_intent']},
        'then':{'properties':{'proposal_id':{'const':'control_plan'}},'required':['proposal_id']}})
    ready=[o['proposal_id'] for o in options if o['status']=='ready_for_approval']
    schema['properties']['proposal_id']['description']='For request_approval use a ready proposal_id from current approval_options. The literal control_plan identifies a control plan; a hash is never an approval ID.'
    if ready:
        schema.setdefault('allOf',[]).append({'if':{'properties':{'action':{'const':'request_approval'}},'required':['action']},
            'then':{'properties':{'proposal_id':{'type':'string','enum':ready}},'required':['proposal_id']}})
    else:
        schema['properties']['action']['enum']=[a for a in schema['properties']['action']['enum'] if a!='request_approval']
    return schema
