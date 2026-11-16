"""Private semantic fault injection. No injected-world labels reach model tools."""
import json
import os
from pathlib import Path

import httpx
from industrial_agent.gateway.dispatcher import DefinitiveNoEffect


class FaultAdapter:
    def __init__(self,adapter,path,*,action,event,query_failures=0):
        self.adapter=adapter;self.path=Path(path);self.action=action;self.event=event;self.query_failures=query_failures

    def __getattr__(self,key):return getattr(self.adapter,key)

    def state(self):return json.loads(self.path.read_text()) if self.path.exists() else {'consumed':False,'queries_remaining':0}

    def save(self,value):
        tmp=self.path.with_suffix('.tmp')
        with tmp.open('w') as f:json.dump(value,f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,self.path)

    def apply(self,op,current):
        state=self.state();matches=json.loads(op['payload_json'])['action']==self.action and not state['consumed']
        if matches and self.event=='before_send':
            state['consumed']=True;self.save(state)
            raise DefinitiveNoEffect('local dispatch terminated before issuing the business request')
        if matches and self.event=='unconfirmed_before_send':
            state.update(consumed=True,queries_remaining=self.query_failures);self.save(state)
            raise httpx.ReadTimeout('business response unavailable')
        self.adapter.apply(op,current)
        if matches and self.event in {'after_commit','control_after_commit'}:
            state.update(consumed=True,queries_remaining=self.query_failures);self.save(state)
            raise httpx.ReadTimeout('business response unavailable')

    def lookup(self,op):
        state=self.state()
        if state['queries_remaining']:
            if state['queries_remaining']>0:state['queries_remaining']-=1
            self.save(state)
            raise httpx.ReadTimeout('operation query unavailable')
        return self.adapter.lookup(op)
