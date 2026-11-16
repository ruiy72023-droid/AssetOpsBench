"""Trusted semantic-event scheduler; private rules are not model observations."""
import json
import os
from pathlib import Path
from urllib.parse import quote

from industrial_agent.state.protocol import user_message,business_changed


class SceneEvents:
    def __init__(self,env,store,sim,trace):self.env,self.store,self.sim,self.trace=env,store,sim,trace

    def trigger(self,semantic_event):
        scenario=json.loads((self.env.root/'private_scenario.json').read_text())
        ledger=json.loads((self.env.root/'events.json').read_text());results=[]
        for i,rule in enumerate(scenario.get('events',[])):
            event_id=rule.get('id','scene_'+str(i))
            if rule['trigger']!=semantic_event or event_id in ledger['consumed']:continue
            if rule['kind']=='external_device_change':
                doc=self.sim.read('SIM_CHILLER_01')
                changes=rule['changes']
                if set(changes)-{'operating_mode','parameters','equipment'}:raise ValueError('unsupported scene mutation')
                applied=doc.setdefault('applied_scene_events',[])
                if event_id not in applied:
                    for k,v in changes.items():doc[k]=v
                    if set(changes)&{'parameters','equipment'}:doc['configuration_version']+=1
                    doc['state_version']+=1;applied.append(event_id)
                    self.sim.client.put(quote(doc['_id'],safe=''),json=doc).raise_for_status()
                latest=self.sim.public_state(doc['_id'])
                business_changed(self.store,'task',doc['_id'],latest['_rev'])
                if set(changes)&{'parameters','equipment'}:
                    business_changed(self.store,'task',doc['_id']+':configuration',str(latest['configuration_version']))
                result={'event_id':event_id,'source':'synthetic_external_actor','device_rev':latest['_rev']}
            elif rule['kind']=='user_cancel':
                user_message(self.store,'task',rule.get('message','取消任务'),cancel=True,event_id='scene_cancel_'+event_id)
                result={'event_id':event_id,'source':'synthetic_user','cancelled':True}
            elif rule['kind']=='revoke_workorder_approval':
                state=self.store.load_task('task');grant=state.get('approval')
                if not grant:raise ValueError('no workorder approval to revoke')
                grant={**grant,'revoked':True}
                self.store.update_task('task',state['state_version'],event_id='scene_revoke_'+event_id,approval=grant)
                result={'event_id':event_id,'source':'synthetic_user','workorder_approval_revoked':True}
            elif rule['kind']=='external_workorder_change':
                state=self.store.load_task('task');target=(state.get('proposal') or {}).get('target_id')
                if not target:raise ValueError('external workorder event needs an existing target')
                from industrial_agent.gateway.workorders import CouchWorkorders
                adapter=CouchWorkorders(self.env.run_id)
                try:
                    doc=adapter.read(target)
                    if not doc:raise ValueError('external workorder target missing')
                    if event_id not in doc.setdefault('applied_scene_events',[]):
                        doc['description']=rule['description'];doc['applied_scene_events'].append(event_id)
                        adapter.client.put(quote(target,safe=''),json=doc).raise_for_status()
                    latest=adapter.read(target)
                finally:adapter.close()
                business_changed(self.store,'task',target,latest['_rev'])
                result={'event_id':event_id,'source':'synthetic_external_actor','workorder_rev':latest['_rev']}
            else:raise ValueError('unknown registered scene event')
            ledger['consumed'].append(event_id);self.env._write(self.env.root/'events.json',ledger)
            self.trace('environment_event',semantic_event=semantic_event,**result);results.append(result)
        return results
