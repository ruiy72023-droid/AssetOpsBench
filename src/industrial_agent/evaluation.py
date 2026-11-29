"""Program evidence certificates and independent business/device validation."""
import json
import uuid

from industrial_agent.environment.simulator import verify_recovery
from industrial_agent.state.store import Conflict, digest


class CompletionVerifier:
    def __init__(self,store,simulator):self.store,self.simulator=store,simulator

    def issue(self,task_id):
        state=self.store.load_task(task_id);device=self.simulator.public_state(state['asset_id'])
        if not verify_recovery(device):raise ValueError('recovery feedback window not satisfied')
        raw=self.simulator.read(state['asset_id'])
        operations=raw['industrial_operations']
        applied=[r for r in operations.values() if r['execution_status']=='applied']
        profile=getattr(self.simulator,'scenario',{}).get('recovery_profile')
        required={'sim_maintenance','sim_start'}
        if profile is not None:
            from .environment.recovery_profiles_20261113 import required_remedy_actions
            required=required_remedy_actions(profile)
        if not required.issubset({r['action'] for r in applied}):
            raise ValueError('no applied maintenance/start evidence' if profile is None else 'no applied required remedy/start evidence')
        for r in applied:
            op=self.store.operation(r['operation_id'])
            if not op or op['task_id']!=task_id or op['status']!='succeeded' or op['payload_hash']!=r['payload_hash']:
                raise ValueError('device action lacks verified task operation')
        certificate={'task_id':task_id,'asset_id':state['asset_id'],'goal_version':state['goal_version'],'device_rev':device['_rev'],
            'feedback_ids':[o['id'] for o in device['observations'][-3:]],'feedback_hash':digest(device['observations'][-3:]),
            'operation_ids':[r['operation_id'] for r in applied],'synthetic':True,'verifier':'persistent_feedback_v1'}
        if profile is not None:
            certificate['verifier']='persistent_feedback_recovery_profiles_v1'
            certificate['recovery_contract_version']=profile['version']
            certificate['required_remedy_actions']=sorted(required)
        cid='completion_'+digest(certificate)[:32]
        certificates=state['completion_certificates'];certificates[cid]=certificate
        self.store.update_task(task_id,state['state_version'],event_id=uuid.uuid4().hex,completion_certificates=certificates)
        return cid

    def validate(self,certificate_id,asset_id,*,task_id=None,require_active=True):
        rows=self.store.connection.execute('SELECT snapshot_json FROM task_snapshots').fetchall()
        found=[]
        for row in rows:
            state=json.loads(row[0]);cert=state.get('completion_certificates',{}).get(certificate_id)
            if cert:found.append((state,cert))
        if len(found)!=1:raise ValueError('unknown or ambiguous completion certificate')
        state,cert=found[0]
        if certificate_id!='completion_'+digest(cert)[:32] or cert['task_id']!=state['task_id']:
            raise Conflict('completion certificate integrity mismatch')
        if ((task_id is not None and state['task_id']!=task_id)
                or (require_active and state['lifecycle']!='RUNNING')
                or cert['asset_id']!=asset_id or cert['goal_version']!=state['goal_version']):
            raise ValueError('completion certificate scope is stale')
        device=self.simulator.public_state(asset_id)
        window = device['observations'][-3:]
        if device['_rev']!=cert['device_rev'] or not verify_recovery(device):
            raise ValueError('completion feedback changed')
        if digest(window)!=cert['feedback_hash'] or [o['id'] for o in window]!=cert['feedback_ids']:
            raise Conflict('completion feedback does not match its bound samples')
        return cert
