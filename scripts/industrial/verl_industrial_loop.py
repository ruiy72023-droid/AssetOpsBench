"""Industrial adapter for verl's PUBLIC AgentLoopBase.

verl owns policy sampling servers, advantages, losses and optimizer updates.
This adapter owns only environment RPC and the actual token/observation boundary.
It never concatenates separately sampled independent contexts.
"""
import asyncio
import hashlib
import json
from pathlib import Path
import time
import uuid

from verl.experimental.agent_loop.agent_loop import AgentLoopBase,AgentLoopMetrics,AgentLoopOutput
from verl_conversation import state_patch
from industrial_agent.recovery_guidance import RECOVERY_GUIDANCE

ROOT=Path(__file__).resolve().parents[2]


def policy_identity(config):
    industrial=config.industrial
    if industrial.get('diagnostic',False):return 'SCRIPTED_OR_BASE_DIAGNOSTIC_NOT_FORMAL_GRPO'
    from industrial_agent.training.experiment import ACTIVE, require_stage
    if ACTIVE.exists():require_stage('grpo')
    if config.trainer.save_freq!=1:raise ValueError('audited initial rollout requires an actual policy checkpoint after every update')
    selection=json.loads(Path(industrial.selection).read_text())
    if not selection.get('dev_evaluated') or not selection.get('sft_improved_or_diagnosed'):raise ValueError('selected SFT/dev gate required before industrial GRPO')
    root=Path(config.trainer.default_local_dir);tracker=root/'latest_checkpointed_iteration.txt'
    if tracker.exists():
        step=int(tracker.read_text().strip());actor=root/f'global_step_{step}'/'actor'
        files=sorted(actor.glob('model_world_size_*_rank_*.pt'))
        if not files:raise ValueError('missing actual current actor checkpoint; cannot invent a policy version')
    else:
        adapter=Path(config.actor_rollout_ref.model.lora_adapter_path)
        if str(adapter.resolve())!=str(Path(selection['selected_adapter']).resolve()):raise ValueError('rollout initial adapter differs from selected SFT')
        files=sorted(adapter.glob('adapter*'))
        if not any(p.suffix=='.safetensors' for p in files):raise ValueError('missing selected adapter weights')
        step=0
    hashes={}
    for file in files:
        h=hashlib.sha256()
        with file.open('rb') as stream:
            while block:=stream.read(8*1024*1024):h.update(block)
        hashes[file.name]=h.hexdigest()
    return hashlib.sha256(json.dumps({'framework_step':step,'actual_policy_files':hashes},sort_keys=True).encode()).hexdigest()


def observation_tokens(tokenizer,observation,last_sampled_token):
    # Format only the NEW observation. Re-rendering old Qwen messages can remove
    # previously sampled thinking delimiters and would corrupt old logprobs.
    sentinel=[{'role':'system','content':'Framework observation fragment delimiter.'}]
    prefix=tokenizer.apply_chat_template(sentinel,tokenize=False,add_generation_prompt=False,enable_thinking=False)
    rendered=tokenizer.apply_chat_template(sentinel+[{'role':'user','content':json.dumps(observation,ensure_ascii=False,separators=(',',':'))}],tokenize=False,add_generation_prompt=True,enable_thinking=False)
    if not rendered.startswith(prefix):raise ValueError('tokenizer cannot safely format an observation fragment')
    boundary=[] if last_sampled_token==tokenizer.eos_token_id else [tokenizer.eos_token_id]
    return boundary+tokenizer.encode('\n'+rendered[len(prefix):],add_special_tokens=False)


class IndustrialAgentLoop(AgentLoopBase):
    _episode_slots=None

    async def run(self,sampling_params,**kwargs):
        # H1 samples the whole G=4 group sequentially; it does not reduce G.
        cls=type(self)
        if cls._episode_slots is None:cls._episode_slots=asyncio.Semaphore(1)
        async with cls._episode_slots:return await self._episode(sampling_params,**kwargs)

    async def _episode(self,sampling_params,**kwargs):
        config=self.config.industrial;version=policy_identity(self.config)
        task_id=kwargs['extra_info']['industrial_task_id'];split=config.split
        worker_id=uuid.uuid4().hex;artifact=Path(config.artifact_root).resolve();artifact.mkdir(parents=True,exist_ok=True)
        log=(artifact/(worker_id+'.worker.log')).open('a')
        worker=await asyncio.create_subprocess_exec('/opt/industrial-envs/env-app/bin/python','-u',str(ROOT/'scripts/industrial/verl_environment_worker.py'),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=log)
        async def rpc(**payload):
            worker.stdin.write((json.dumps(payload,ensure_ascii=False)+'\n').encode());await worker.stdin.drain()
            line=await worker.stdout.readline()
            if not line:raise RuntimeError('industrial environment worker exited; retain its log and namespace')
            response=json.loads(line)
            if not response['ok']:raise RuntimeError('environment '+response['kind']+': '+response['reason'])
            return response['result']
        finalized=False
        try:
            start=await rpc(command='initialize',task_id=task_id,split=split,dataset=config.get('dataset','data/industrial/benchmark_v4'),reward_mode=config.reward_mode,rag_device=config.get('rag_device','cuda:0'),artifact_root=str(artifact),policy_version=version)
            view=start['view'];first_view=view
            system=('You coordinate three real frozen API experts in a synthetic industrial environment. Return exactly ONE coordinator JSON action. '
                    'Use the current task_id and state_version. Observe permissions, evidence freshness, precise proposal approvals, and unresolved-operation barriers. '
                    'Delegate monitoring for observations/feedback, knowledge for applicable documents, workorder for drafts/proposals/approved execution. '
                    'Return compact JSON, omitting unused/default/null fields; keep instruction under 300 characters and question under 150. '
                    'For request_approval select a ready proposal_id from current approval_options, never a hash. '
                    'If all proposals are stale refresh the listed dependencies and explicitly regenerate before approval; do not revive old grants. '
                    'Draft-only permits no writes. Approval is for the concrete proposal hash or the whole control_plan, then delegate execution of that exact approved object. '
                    'Never invent evidence, inspection findings, completion certificates or successful repairs. Applied controls are not proof of recovery. '
                    'Use wait_external for distinct simulation feedback times and monitoring verification before workorder completion. '
                    'Unknown/submitted operations require verification, waiting or justified handoff; never blindly repeat. '
                    'Later observations are lossless RFC6902 state_patch operations applied to the last visible state; old messages are retained. '
                    'Full cited records remain available through the experts and read_expert_result. All controls and conclusions are simulation-only. '
                    +RECOVERY_GUIDANCE+'Schema: '+json.dumps(start['action_schema']))
            messages=[{'role':'system','content':system},{'role':'user','content':json.dumps(view,ensure_ascii=False,separators=(',',':'))}]
            prefix=self.tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
            initial=list(prefix);responses=[];mask=[];logps=[];turns=0;generate_seconds=tool_seconds=0.;reason=None
            rollout=self.config.actor_rollout_ref.rollout;maximum=int(rollout.max_model_len)
            from industrial_agent.config import load_budget
            action_limit=load_budget()[0]['generation']['coordinator_max_new_tokens']
            if action_limit>1024:raise ValueError('coordinator output exceeds audited reserve')
            if len(initial)>int(rollout.prompt_length):raise ValueError('initial industrial prompt exceeds frozen framework capacity; no truncation')
            while view['lifecycle']=='RUNNING':
                if len(prefix)+action_limit>maximum or len(responses)+action_limit>int(rollout.response_length):reason='framework_context_capacity_exhausted_no_truncation';break
                parameters={**sampling_params,'max_tokens':action_limit,'temperature':1.,'top_p':1.,'top_k':-1,'repetition_penalty':1.,'logprobs':True}
                before=time.monotonic();generated=await self.server_manager.generate(worker_id,prompt_ids=list(prefix),sampling_params=parameters);generate_seconds+=time.monotonic()-before
                ids=list(generated.token_ids);probabilities=generated.log_probs
                if not ids or probabilities is None or len(ids)!=len(probabilities):raise ValueError('native behavior-policy tokens/logprobs missing or misaligned')
                content=self.tokenizer.decode(ids,skip_special_tokens=True);tokens_before=list(prefix);prefix+=ids;responses+=ids;mask += [1]*len(ids);logps+=list(probabilities);turns+=1
                with (artifact/(worker_id+'.tokens.jsonl')).open('a') as f:f.write(json.dumps({'turn':turns,'run_id':start['run_id'],'policy_version':version,'input_ids':tokens_before,'action_ids':ids,'old_logps':probabilities,'action_mask':[1]*len(ids)})+'\n')
                before=time.monotonic();result=await rpc(command='step',content=content,view_version=view['state_version'],messages=messages,input_tokens=len(tokens_before),output_tokens=len(ids),policy_version=version);tool_seconds+=time.monotonic()-before
                current=result['view']
                if current['lifecycle']!='RUNNING':view=current;break
                observation={'state_patch':state_patch(view,current)}
                extension=observation_tokens(self.tokenizer,observation,ids[-1])
                if len(prefix)+len(extension)+action_limit>maximum or len(responses)+len(extension)+action_limit>int(rollout.response_length):view=current;reason='framework_context_capacity_exhausted_no_truncation';break
                prefix+=extension;responses+=extension;mask += [0]*len(extension);logps += [0.]*len(extension)
                messages += [{'role':'assistant','content':content},{'role':'user','content':json.dumps(observation,ensure_ascii=False,separators=(',',':'))}];view=current
            if not responses:raise ValueError('no sampled action tokens; cannot fabricate a training trajectory')
            result=await rpc(command='finalize',reason=reason,reward_mode=config.reward_mode);finalized=True
            if policy_identity(self.config)!=version:raise ValueError('current policy checkpoint changed inside an episode/group')
            if initial+responses!=prefix or len(mask)!=len(responses) or len(logps)!=len(responses):raise ValueError('native episode token/mask alignment failure')
            if not config.get('diagnostic',False) and result['verdict']['lifecycle']=='FAILED_BLOCKED':raise RuntimeError('industrial rollout infrastructure/capacity failure; do not treat it as a valid optimization sample')
            return AgentLoopOutput(prompt_ids=initial,response_ids=responses,response_mask=mask,response_logprobs=logps,reward_score=result['reward'],num_turns=turns,
                metrics=AgentLoopMetrics(generate_sequences=generate_seconds,tool_calls=tool_seconds),
                extra_fields={'reward_extra_info':{'run_id':result['run_id'],'policy_version':version,'initial_scenario_hash':start['initial_scenario_hash'],'independent_success':result['verdict']['success'],'diagnostic_only':bool(config.get('diagnostic',False))}})
        finally:
            if worker.returncode is None:
                worker.stdin.close()
                try:await asyncio.wait_for(worker.wait(),timeout=30)
                except asyncio.TimeoutError:worker.terminate();await worker.wait()
            log.close()
