import json
from pathlib import Path
from scripts.industrial.single_agent_baseline import SingleAgentRuntime
from industrial_agent.backends import ScriptedBackend
from tests.industrial.test_continuation import new_env


def test_single_model_native_tools_use_actual_store_and_common_gateway():
    env,s,sim=new_env();s.close();sim.close()
    class OneModel:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=8192
        def __init__(self):self.calls=0;self.trace=env.root/'single.scripted.jsonl'
        def chat(self,messages,**options):
            self.calls+=1
            if messages[0]['content'].startswith('用中文'):return {'role':'assistant','content':'仿真观测完成，未执行写入。'},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
            view=json.loads(messages[-1]['content'])['state']
            if not view['evidence']:name,args='monitoring__sim_read_state',{}
            else:name,args='act',{'task_id':'task','state_version':view['state_version'],'action':'finish'}
            return {'role':'assistant','content':None,'tool_calls':[{'id':'call'+str(self.calls),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    model=OneModel();providers={r:ScriptedBackend([],env.root/(r+'.scripted.jsonl')) for r in ('monitoring','knowledge','workorder')};providers['coordinator']=model
    r=SingleAgentRuntime(env.run_id,providers=providers)
    try:
        message='只读取SIM_CHILLER_01的当前仿真观测。';r.bootstrap_task(message,'query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':message,'kind':'query'})
        result=r.run();assert result['lifecycle']=='COMPLETED' and result['evidence'] and not result['operations']
        assert model.calls==3 and all(p.calls==0 for key,p in providers.items() if key!='coordinator')
    finally:r.close()
