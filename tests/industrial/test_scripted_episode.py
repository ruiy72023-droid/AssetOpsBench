"""G=4 actual sandbox isolation with scripted experts; NOT model/RL training."""
import json
from pathlib import Path

from industrial_agent.runtime import Runtime
from tests.industrial.test_continuation import new_env


class StateAwareScript:
    backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=8192
    def __init__(self,role,path):self.role=role;self.trace=Path(path);self.step=0
    def chat(self,messages,**options):
        self.step+=1
        if self.role=='coordinator':
            if messages[0]['content'].startswith('用中文'):
                message={'role':'assistant','content':'仿真只读观测完成，没有工单或控制写入。'}
            else:
                view=json.loads(messages[-1]['content'])
                action='delegate_monitoring' if not view['evidence'] else 'finish'
                message={'role':'assistant','content':json.dumps({'task_id':'task','state_version':view['state_version'],'action':action,'instruction':'Read actual persisted synthetic observations only.'})}
        elif self.role=='monitoring':
            if self.step==1:name,args='sim_read_state',{}
            else:
                actual=json.loads(messages[-1]['content']);name='submit_expert_result';args={'asset_id':'SIM_CHILLER_01','summary':'Observed persisted initial synthetic flow; no recovery/real-plant claim.','evidence_ids':[actual['evidence_id']]}
            message={'role':'assistant','content':None,'tool_calls':[{'id':'call_'+str(self.step),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
        else:raise AssertionError('this query must not call unused experts')
        with self.trace.open('a') as f:f.write(json.dumps({'backend':'scripted','external_api_called':False,'message':message})+'\n')
        return message,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}


def test_four_scripted_multiturn_episodes_are_independent_real_sandboxes():
    envs=[];runtimes=[]
    try:
        for index in range(4):
            env,s,sim=new_env();envs.append(env);s.close();sim.close()
            providers={role:StateAwareScript(role,env.root/(role+'.scripted.jsonl')) for role in ('coordinator','monitoring','knowledge','workorder')}
            r=Runtime(env.run_id,providers=providers);runtimes.append(r)
            message='只读取SIM_CHILLER_01的仿真观测，不进行写操作。'
            r.bootstrap_task(message,'query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':message,'kind':'query'})
            state=r.run()
            assert state['lifecycle']=='COMPLETED' and not state['operations'] and state['evidence']
            assert providers['monitoring'].step==2 and providers['coordinator'].step==3
            assert not r.sim.read('SIM_CHILLER_01')['industrial_operations']
        assert len({r.env.prefix for r in runtimes})==4
        runtimes[0].sim.advance('SIM_CHILLER_01',ticks=3,event_id='isolation_probe')
        assert [r.sim.public_state('SIM_CHILLER_01')['simulation_time'] for r in runtimes]==[3,0,0,0]
    finally:
        for r in runtimes:r.close()
