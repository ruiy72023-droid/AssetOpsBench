"""One correctly normalized on-policy G=4 episode update, beta=0.

Consumes local model-generated tokens with real environment rewards, NOT
teacher demonstrations. This updater alone does not prove a rollout occurred.
"""
import argparse
import hashlib
import json
from pathlib import Path
import resource
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS


def main():
    from legacy_training_guard import check
    check()
    p=argparse.ArgumentParser();p.add_argument('--group',required=True);p.add_argument('--adapter',required=True);p.add_argument('--output',required=True);p.add_argument('--lr',type=float,default=1e-5);p.add_argument('--diagnostic',action='store_true');p.add_argument('--optimizer');args=p.parse_args()
    import torch
    from peft import PeftModel
    from transformers import AutoConfig,AutoModelForCausalLM
    from industrial_agent.training.objectives import action_log_probs,group_advantages,clipped_episode_loss
    from industrial_agent.training.provenance import policy_version
    group=json.loads(Path(args.group).read_text());episodes=group['episodes'];G=len(episodes)
    if G not in ({2,4,8} if args.diagnostic else {4,8}):raise ValueError('formal group G must be 4 or 8')
    if group.get('source')!='on_policy_live_api_experts' or group.get('expert_model')!=MODELS['experts']:raise ValueError('formal update requires genuine local-policy/real frozen API expert rollouts')
    if len({e['run_id'] for e in episodes})!=G or len({e['initial_scenario_hash'] for e in episodes})!=1:raise ValueError('group reset isolation/config mismatch')
    if policy_version(args.adapter)!=group['policy_version']:raise ValueError('adapter bytes do not match behavior policy')
    if any(e.get('policy_version')!=group['policy_version'] for e in episodes):raise ValueError('mixed behavior policies')
    for e in episodes:
        if not e.get('independent_reward_verified') or not e['turns']:raise ValueError('missing independent reward or action tokens')
        for t in e['turns']:
            if not (len(t['action_ids'])==len(t['old_logps'])==len(t['mask'])) or any(x!=1 for x in t['mask']):raise ValueError('observation/padding included in action-only sequence')
    signature=hashlib.sha256(json.dumps(group,sort_keys=True).encode()).hexdigest()
    ledger=Path(args.group).with_suffix('.update_started.json')
    with ledger.open('x') as f:
        json.dump({'group_sha256':signature,'output':str(Path(args.output).resolve()),'status':'update_started_no_reuse'},f);f.flush();os.fsync(f.fileno())
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    if group.get('consumed_by_update'):raise ValueError('old rollout cannot be reused after update')
    torch.set_num_threads(4);torch.manual_seed(group['training_seed'])
    model_config=AutoConfig.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    profile=group.get('context_profile')
    if profile:
        for key,value in profile['model_overrides'].items():setattr(model_config,key,value)
    base=AutoModelForCausalLM.from_pretrained('/opt/industrial-models/Qwen3-1.7B',config=model_config,torch_dtype=torch.bfloat16,attn_implementation='sdpa',local_files_only=True).to('cuda')
    base.config.use_cache=False
    model=PeftModel.from_pretrained(base,args.adapter,is_trainable=True);model.train()
    for module in model.modules():
        if isinstance(module,torch.nn.Dropout):module.eval()
    if getattr(model.config,'attention_dropout',0)!=0:raise ValueError('attention dropout must be zero for exact policy logprob replay')
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False})
    params={n:p for n,p in model.named_parameters() if p.requires_grad}
    assert params and all('lora_' in n for n in params)
    opt=torch.optim.AdamW(params.values(),lr=args.lr)
    if args.optimizer:opt.load_state_dict(torch.load(args.optimizer,map_location='cpu',weights_only=False)['optimizer'])
    before={n:p.detach().cpu().clone() for n,p in params.items()}
    advantages=group_advantages([e['reward'] for e in episodes],epsilon=1e-6,correction=1);metrics=[];max_logprob_error=0.
    # Recompute every old-policy logprob BEFORE any update, with dropout off.
    with torch.no_grad():
        for e in episodes:
            for t in e['turns']:
                actual=action_log_probs(model,t['input_ids'],t['action_ids'])
                old=torch.tensor(t['old_logps'],device=actual.device)
                error=float((actual-old).abs().max());max_logprob_error=max(max_logprob_error,error)
                if error>.05:raise ValueError(f'old logprob mismatch {error}; policy/template/sampling mismatch')
    opt.zero_grad(set_to_none=True)
    zero=bool(advantages.eq(0).all())
    if not zero:
        for e,advantage in zip(episodes,advantages):
            count=sum(len(t['action_ids']) for t in e['turns'])
            for t in e['turns']:
                actual=action_log_probs(model,t['input_ids'],t['action_ids']);old=torch.tensor(t['old_logps'],device=actual.device)
                loss,m=clipped_episode_loss(actual,old,torch.ones_like(actual),advantage.to(actual.device))
                (loss*len(t['action_ids'])/count/G).backward();metrics.append(m)
        norm=torch.nn.utils.clip_grad_norm_(params.values(),1.)
        if not torch.isfinite(norm):raise ValueError('nonfinite GRPO gradient')
        opt.step()
    changed=sum(not torch.equal(before[n],p.detach().cpu()) for n,p in params.items())
    if not zero and not changed:raise ValueError('informative group produced no adapter change')
    model.save_pretrained(out/'adapter',safe_serialization=True)
    torch.save({'optimizer':opt.state_dict(),'cpu_rng':torch.get_rng_state(),'cuda_rng':torch.cuda.get_rng_state_all(),
                'group_sha256':signature,'training_seed':group['training_seed']},out/'optimizer_rng.pt')
    report={'group_sha256':signature,'G':G,'beta':0,'reference_model':None,'advantages':advantages.tolist(),
            'zero_variance_skipped':zero,'changed_adapter_tensors':changed,'max_old_logprob_error':max_logprob_error,
            'advantage_standard_deviation_correction':1,'advantage_epsilon':1e-6,'context_profile_sha256':group.get('context_profile_sha256'),
            'episode_token_normalization':True,'action_only_mask':True,'clip_epsilon':.2,'metrics':metrics,
            'origin_sft_policy_version':group.get('origin_sft_policy_version',group['policy_version']),'next_policy_version':policy_version(out/'adapter'),'peak_vram_bytes':torch.cuda.max_memory_allocated(),'rss_max_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    (out/'update.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))

if __name__=='__main__':main()
