"""Validate a pending exact proposal before recording simulated consent."""
from .state.store import digest
from .state.planning import validate_provenance

VERSION='validate_before_simulated_consent_v1_20261118'

def validate_pending(runtime):
    state=runtime.state();q=state.get('pending_question') or {}
    if state['lifecycle']!='WAITING_USER' or q.get('answered') or q.get('kind') not in {'workorder_approval','control_approval'}:
        raise ValueError('no unanswered concrete approval request')
    if q['kind']=='control_approval':
        p=state.get('approved_plan') or {}
        if not p or p.get('hash')!=q.get('proposal_hash'):raise ValueError('approval request does not match current plan')
        if digest({k:v for k,v in p.items() if k!='hash'})!=p['hash']:raise ValueError('control plan hash invalid')
        if not isinstance(p.get('steps'),list) or not p['steps']:raise ValueError('empty control plan cannot be approved')
        from .environment.approved_plan import build_plan
        if build_plan(p['asset_id'],p['initial_rev'],p['steps'])!=p:raise ValueError('control plan payload invalid')
        if p['asset_id']!=state['asset_id'] or not {s['action'] for s in p['steps']}.issubset(state['permissions']):
            raise PermissionError('control plan exceeds current task permissions')
        validate_provenance(state,p['hash'])
        if runtime.sim.public_state(state['asset_id'])['_rev']!=p['initial_rev']:raise ValueError('control approval requires current device revision')
    else:
        p=state.get('proposal') or {}
        if not p or p.get('hash')!=q.get('proposal_hash'):raise ValueError('approval request does not match current workorder proposal')
        from .gateway.dispatcher import proposal
        rebuilt=proposal(p['payload']['asset_id'],p['payload']['action'],p['payload']['arguments'],
                         target_id=p['target_id'],expected_rev=p['expected_rev'],version=p['version'])
        if rebuilt!=p:raise ValueError('workorder proposal identity invalid')
        if p['payload']['asset_id']!=state['asset_id'] or p['payload']['action'] not in state['permissions']:
            raise PermissionError('workorder proposal exceeds current task permissions')
        validate_provenance(state,p['hash'])
        if p['payload']['action']!='create_workorder':
            current=runtime.wo.read(p['target_id'])
            if not current or current['_rev']!=p['expected_rev']:raise ValueError('workorder approval requires current business revision')
    return {'approval_kind':q['kind'],'proposal_hash':p['hash'],'permissions_checked':True,'dependencies_checked':True,'revision_checked':True}
