"""Episode-normalized clipped policy objective, beta=0 (no reference KL)."""
import torch


def group_advantages(rewards, epsilon=1e-8, *, correction=0):
    rewards=torch.as_tensor(rewards,dtype=torch.float32)
    if rewards.ndim!=1 or rewards.numel()<2 or not torch.isfinite(rewards).all():
        raise ValueError('a finite reward group with G>=2 is required')
    if correction not in (0,1):raise ValueError('unsupported variance correction')
    std=rewards.std(unbiased=bool(correction))
    # The formal correction=1 path matches pinned Verl even for very small
    # but informative reward differences. Preserve legacy correction=0 rules.
    zero=std==0 if correction else std<=epsilon
    return torch.zeros_like(rewards) if zero else (rewards-rewards.mean())/(std+epsilon)


def clipped_episode_loss(new_logps,old_logps,mask,advantage,clip_epsilon=.2):
    if not (new_logps.shape==old_logps.shape==mask.shape) or new_logps.ndim!=1:
        raise ValueError('one aligned episode action-token vector is required')
    valid=mask.bool()
    if not valid.any() or not torch.isfinite(new_logps[valid]).all() or not torch.isfinite(old_logps[valid]).all():
        raise ValueError('empty or non-finite action token set')
    # Index first: NaNs from unscored observation positions must not enter loss.
    ratio=torch.exp(new_logps[valid]-old_logps[valid].detach())
    unclipped=ratio*advantage
    clipped=ratio.clamp(1-clip_epsilon,1+clip_epsilon)*advantage
    loss=-torch.minimum(unclipped,clipped).mean()
    metrics={'valid_tokens':int(valid.sum()),'clip_fraction':float(((ratio-1).abs()>clip_epsilon).float().mean().detach()),
             'approx_old_policy_kl':float(((ratio-1)-(new_logps[valid]-old_logps[valid])).mean().detach())}
    return loss,metrics


def action_log_probs(model,input_ids,action_ids):
    if not input_ids or not action_ids:raise ValueError('context and action must be nonempty')
    device=next(model.parameters()).device
    ids=torch.tensor([input_ids+action_ids],dtype=torch.long,device=device)
    # Last context token predicts first action; the action's final token does
    # not predict another supervised token. Full context, action-only logits.
    logits=model(input_ids=ids,logits_to_keep=len(action_ids)+1).logits[0,:-1].float()
    labels=torch.tensor(action_ids,dtype=torch.long,device=device)
    return torch.log_softmax(logits,dim=-1).gather(-1,labels[:,None]).squeeze(-1)


def encode_decision(tokenizer,messages,completion,context_limit=8192,*,include_template_suffix=False):
    prompt=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
    action=tokenizer.encode(completion,add_special_tokens=False)+[tokenizer.eos_token_id]
    if include_template_suffix:
        rendered=tokenizer.apply_chat_template(messages+[{'role':'assistant','content':completion}],tokenize=True,add_generation_prompt=False,enable_thinking=False,return_dict=False)
        if rendered[:len(prompt)]!=prompt or rendered[len(prompt):len(prompt)+len(action)]!=action:
            raise ValueError('template action alignment changed')
        action=rendered[len(prompt):]
    if len(prompt)+len(action)>context_limit:raise ValueError('context_overflow_no_truncation')
    ids=prompt+action;labels=[-100]*len(prompt)+action
    if not action or any(x!=-100 for x in labels[:len(prompt)]):raise AssertionError('invalid loss mask')
    return {'input_ids':ids,'labels':labels,'prompt_ids':prompt,'action_ids':action,'supervised_tokens':len(action)}
