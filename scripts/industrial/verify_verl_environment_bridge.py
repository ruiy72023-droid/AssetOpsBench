"""Official AgentLoop + actual industrial DB/API expert diagnostic.

Coordinator is SCRIPTED, logprobs are synthetic placeholders, NO optimizer is
used. This validates environment/IO boundaries only, never genuine GRPO credit.
"""
import argparse
import asyncio
import json
from pathlib import Path
import re
from types import SimpleNamespace


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
    from omegaconf import OmegaConf
    from transformers import AutoTokenizer
    from verl_industrial_loop import IndustrialAgentLoop
    async def scenario():
        tokenizer=AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
        class ScriptedCoordinator:
            def __init__(self):self.turn=0;self.version=None
            async def generate(self,request_id,*,prompt_ids,sampling_params):
                self.turn+=1
                text=tokenizer.decode(prompt_ids,skip_special_tokens=False)
                data=json.loads(re.findall(r'<\|im_start\|>user\n(.*?)<\|im_end\|>',text,re.S)[-1])
                if 'state_patch' not in data:self.version=data['state_version']
                else:
                    for change in data['state_patch']:
                        if change['path']=='/state_version':self.version=change['value']
                if self.turn>2:raise RuntimeError('scripted two-action contract failed; not expanding into a policy test')
                action={'task_id':'task','state_version':self.version,'action':'delegate_monitoring' if self.turn==1 else 'finish',
                        'instruction':'读取SIM_CHILLER_01实际仿真状态和数值质量，提供真实证据ID；不要写入。' if self.turn==1 else '当前仿真只读状态查询已核验，未修改设备。'}
                if self.turn==2:action['lifecycle']='COMPLETED'
                ids=tokenizer.encode(json.dumps(action,ensure_ascii=False,separators=(',',':')),add_special_tokens=False)+[tokenizer.eos_token_id]
                return SimpleNamespace(token_ids=ids,log_probs=[-1.]*len(ids))
        config=OmegaConf.create({'industrial':{'diagnostic':True,'split':'train','reward_mode':'terminal','artifact_root':str(out/'episodes'),'rag_device':'cuda:0'},
                                'actor_rollout_ref':{'rollout':{'max_model_len':32768,'prompt_length':8192,'response_length':24576}}})
        loop=IndustrialAgentLoop(trainer_config=SimpleNamespace(config=config),server_manager=ScriptedCoordinator(),tokenizer=tokenizer,processor=None)
        result=await loop.run({'temperature':1.,'top_p':1.},extra_info={'industrial_task_id':'v2_query_00'})
        report={'source':'SCRIPTED_COORDINATOR_REAL_ENVIRONMENT_AND_QWEN_EXPERT','formal_grpo':False,'actual_policy_sampling':False,'optimizer_updates':0,
                'coordinator_turns':result.num_turns,'prompt_tokens':len(result.prompt_ids),'response_tokens':len(result.response_ids),'action_tokens':sum(result.response_mask),
                'observation_tokens':result.response_mask.count(0),'mask_aligned':len(result.response_ids)==len(result.response_mask)==len(result.response_logprobs),
                'reward':result.reward_score,'details':result.extra_fields}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
        if not report['mask_aligned'] or not report['details']['reward_extra_info']['independent_success']:raise RuntimeError('actual environment bridge diagnostic failed; inspect preserved raw verdict')
    asyncio.run(scenario())


if __name__=='__main__':main()
