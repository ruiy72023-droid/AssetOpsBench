"""Official AgentLoop adapter contract; scripted IO, NOT industrial RL credit."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

pytest.importorskip('verl')
from omegaconf import OmegaConf
from transformers import AutoTokenizer
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/industrial'))
from verl_industrial_loop import IndustrialAgentLoop


def test_native_framework_loop_keeps_sampled_prefix_and_masks_observations(tmp_path,monkeypatch):
    async def scenario():
        tokenizer=AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
        requests=[];calls=[];generated=[]
        class Worker:
            returncode=None
            def __init__(self):self.stdin=self;self.stdout=self;self.responses=[];self.turn=0
            def write(self,data):
                request=json.loads(data);requests.append(request)
                if request['command']=='initialize':
                    result={'run_id':'SCRIPTED_TEST_ONLY','initial_scenario_hash':'scripted','view':{'task_id':'task','state_version':7,'lifecycle':'RUNNING','permissions':[]},'action_schema':{'type':'object'}}
                elif request['command']=='step':
                    self.turn+=1
                    result={'view':{'task_id':'task','state_version':7+self.turn,'lifecycle':'RUNNING' if self.turn==1 else 'COMPLETED','permissions':[]}}
                else:
                    assert request['command']=='finalize'
                    result={'run_id':'SCRIPTED_TEST_ONLY','reward':10.,'verdict':{'success':True,'lifecycle':'COMPLETED'}}
                self.responses.append((json.dumps({'ok':True,'result':result})+'\n').encode())
            async def drain(self):pass
            async def readline(self):return self.responses.pop(0)
            def close(self):self.returncode=0
            async def wait(self):return self.returncode
        worker=Worker()
        async def spawn(*args,**kwargs):return worker
        monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
        class Server:
            async def generate(self,request_id,*,prompt_ids,sampling_params):
                calls.append(list(prompt_ids));assert sampling_params['temperature']==1. and sampling_params['top_p']==1. and sampling_params['max_tokens']==512
                action={'task_id':'task','state_version':6+len(calls),'action':'delegate_monitoring' if len(calls)==1 else 'finish'}
                ids=tokenizer.encode(json.dumps(action,separators=(',',':')),add_special_tokens=False)+[tokenizer.eos_token_id]
                generated.append(ids)
                return SimpleNamespace(token_ids=ids,log_probs=[-1.]*len(ids))
        config=OmegaConf.create({'industrial':{'diagnostic':True,'split':'train','reward_mode':'terminal','artifact_root':str(tmp_path)},
                                'actor_rollout_ref':{'rollout':{'max_model_len':32768,'prompt_length':8192,'response_length':24576}}})
        loop=IndustrialAgentLoop(trainer_config=SimpleNamespace(config=config),server_manager=Server(),tokenizer=tokenizer,processor=None)
        result=await loop.run({'temperature':1.,'top_p':1.},extra_info={'industrial_task_id':'scripted_only'})
        assert len(calls)==2 and calls[1][:len(calls[0])+len(generated[0])]==calls[0]+generated[0]
        assert len(result.response_ids)==len(result.response_mask)==len(result.response_logprobs)
        assert sum(result.response_mask)==sum(map(len,generated)) and 0 in result.response_mask
        assert all(lp==(-1. if mask else 0.) for lp,mask in zip(result.response_logprobs,result.response_mask))
        steps=[request for request in requests if request['command']=='step']
        assert [r['input_tokens'] for r in steps]==list(map(len,calls))
        assert result.extra_fields['reward_extra_info']['diagnostic_only'] is True
    asyncio.run(scenario())
