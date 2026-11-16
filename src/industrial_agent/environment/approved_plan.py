"""Execute the exact preapproved control sequence without repeated confirmations.

This is an engineering workflow executor; it does not pretend to be the model
coordinator. It neither grants new effects nor declares a device recovered.
"""
import uuid
import json

from industrial_agent.gateway.dispatcher import approve,proposal
from industrial_agent.state.store import digest


def record_verified_plan_step(store,gateway,task_id,operation):
    """Account for a verified own step without submitting any next effect."""
    state=store.load_task(task_id)
    plan=state.get('approved_plan') or {};progress=state.get('plan_progress') or {}
    grant=state.get('plan_approval') or {};index=progress.get('index',0)
    if (not plan or operation['status']!='succeeded' or operation['target_type']!='device'
            or operation['logical_step_key']!=plan['hash']+':'+str(index)):
        return False
    if (state['lifecycle']!='RUNNING' or grant.get('revoked')
            or grant.get('plan_hash')!=plan['hash'] or grant.get('goal_version')!=state['goal_version']):
        return False
    from industrial_agent.state.store import Conflict
    step=plan['steps'][index];payload=json.loads(operation['payload_json'])
    receipt=json.loads(operation.get('receipt_json') or '{}')
    if (payload!={'asset_id':plan['asset_id'],**step}
            or receipt.get('execution_status')!='applied'
            or receipt.get('operation_id')!=operation['operation_id']
            or receipt.get('payload_hash')!=operation['payload_hash']):
        raise Conflict('verified control receipt does not match the current plan step')
    view=store.connection.execute('SELECT observed_rev,snapshot_json FROM business_views WHERE source_db=? AND object_id=?',
        (gateway.adapter.db_name,plan['asset_id'])).fetchone()
    if not view:raise Conflict('verified control has no observed business view')
    current=json.loads(view[1])
    if getattr(store,'owned_time_progress',False):
        from industrial_agent.environment.simulator import public_document
        from industrial_agent.state.owned_time_progress_20261114 import proven_tick_document
        if proven_tick_document(store,state,public_document(current),view[0]) is None:
            from industrial_agent.state.protocol import business_changed
            business_changed(store,task_id,plan['asset_id'],view[0])
            raise Conflict('verified receipt has an unexplained device revision; original plan cannot adopt it')
    before=receipt.get('before_configuration_version');after=receipt.get('after_configuration_version')
    if (before is None or after!=before+(1 if step['action']=='sim_set_parameter' else 0)
            or after!=current.get('configuration_version')
            or receipt.get('after_operating_mode')!=current.get('operating_mode')):
        raise Conflict('external device change prevents adopting verified plan progress')
    store.update_task(task_id,state['state_version'],event_id=operation['operation_id']+':plan_advanced',
        plan_progress={'index':index+1,'expected_rev':view[0],
                       'operations':progress['operations']+[operation['operation_id']]})
    if getattr(store,'owned_time_progress',False):
        from industrial_agent.state.owned_time_progress_20261114 import remember_plan
        remember_plan(store,store.load_task(task_id),'step_verified')
    return True


def build_plan(asset_id,initial_rev,steps):
    for step in steps:
        if not step["action"].startswith("sim_"):raise ValueError("control plan only")
        proposal(asset_id,step["action"],step["arguments"],target_id=asset_id,expected_rev=initial_rev)
    plan={"asset_id":asset_id,"initial_rev":initial_rev,"steps":steps,"version":1,"synthetic":True}
    plan["hash"]=digest(plan)
    return plan


def grant_plan(store,task_id,plan,*,principal,expires_at=None):
    state=store.load_task(task_id)
    if state["asset_id"]!=plan["asset_id"] or not set(s["action"] for s in plan["steps"]).issubset(state["permissions"]):
        raise PermissionError("plan exceeds task permissions")
    grant={"id":"plan_approval_"+plan["hash"][:24],"plan_hash":plan["hash"],"goal_version":state["goal_version"],
           "principal":principal,"expires_at":expires_at,"revoked":False,"synthetic":True}
    extra={}
    if getattr(store,'owned_control_progress',False):
        from industrial_agent.state.owned_control_progress_20261114 import approval_nodes
        extra['plan_nodes']=approval_nodes(state,plan)
    result=store.update_task(task_id,state["state_version"],event_id=uuid.uuid4().hex,approved_plan=plan,plan_approval=grant,
        plan_progress={"index":0,"expected_rev":plan["initial_rev"],"operations":[]},**extra)
    if getattr(store,'owned_time_progress',False):
        from industrial_agent.state.owned_time_progress_20261114 import remember_plan
        remember_plan(store,result,'approved')
    return result


def run_approved_plan(store,gateway,task_id):
    while True:
        state=store.load_task(task_id)
        plan=state["approved_plan"];progress=state["plan_progress"];grant=state["plan_approval"]
        if state["lifecycle"]!="RUNNING" or grant["revoked"] or grant["goal_version"]!=state["goal_version"]:
            raise PermissionError("task/plan is inactive or approval revoked")
        index=progress["index"]
        if index==len(plan["steps"]):return {"execution":"applied","effect":"requires_feedback_verification","operations":progress["operations"]}
        step=plan["steps"][index]
        p=proposal(plan["asset_id"],step["action"],step["arguments"],target_id=plan["asset_id"],expected_rev=progress["expected_rev"])
        a=approve(p,goal_version=state["goal_version"],principal=grant["principal"],expires_at=grant["expires_at"])
        a["parent_plan_hash"]=plan["hash"]
        # Reuse the exact prepared proposal after interruption, preserving the
        # operation identity. This is a derived admission under one parent grant.
        if state["proposal"]!=p or state["approval"]!=a:
            store.update_task(task_id,state["state_version"],event_id=uuid.uuid4().hex,proposal=p,approval=a)
        op=gateway.prepare(task_id,plan["hash"]+":"+str(index))
        result=gateway.submit(op["operation_id"])
        if result["status"]!="succeeded":
            return {"execution":result["status"],"operation_id":op["operation_id"],"effect":"unverified"}
        # This version comes from the committed acknowledgement. A later
        # external change cannot silently become the next step's precondition.
        view=store.connection.execute("SELECT observed_rev FROM business_views WHERE source_db=? AND object_id=?",
            (gateway.adapter.db_name,plan["asset_id"])).fetchone()
        observation=store.connection.execute("SELECT snapshot_json FROM business_views WHERE source_db=? AND object_id=?",(gateway.adapter.db_name,plan['asset_id'])).fetchone()
        current=__import__('json').loads(observation[0]);receipt=__import__('json').loads(result['receipt_json'])
        if getattr(store,'owned_time_progress',False):
            from industrial_agent.environment.simulator import public_document
            from industrial_agent.state.owned_time_progress_20261114 import proven_tick_document
            if proven_tick_document(store,store.load_task(task_id),public_document(current),view[0]) is None:
                from industrial_agent.state.store import Conflict
                raise Conflict('control acknowledgement has unexplained revision ancestry')
        if receipt.get('before_configuration_version') is not None and receipt.get('after_configuration_version')!=receipt['before_configuration_version']+(1 if receipt['action']=='sim_set_parameter' else 0):
            from industrial_agent.state.store import Conflict
            raise Conflict('configuration changed between control acceptance and execution; original plan cannot silently adopt it')
        if receipt.get('after_configuration_version') is not None and (receipt['after_configuration_version']!=current['configuration_version'] or receipt['after_operating_mode']!=current['operating_mode']):
            from industrial_agent.state.store import Conflict
            raise Conflict('external device change after own control receipt; do not adopt it as next approved precondition')
        state=store.load_task(task_id)
        updated={"index":index+1,"expected_rev":view[0],"operations":progress["operations"]+[op["operation_id"]]}
        store.update_task(task_id,state["state_version"],event_id=op["operation_id"]+":plan_advanced",plan_progress=updated)
        if getattr(store,'owned_time_progress',False):
            from industrial_agent.state.owned_time_progress_20261114 import remember_plan
            remember_plan(store,store.load_task(task_id),'step_applied')
