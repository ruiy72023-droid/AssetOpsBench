"""H1 BF16 LoRA SFT. Requires independently accepted, train-only episode data."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import resource
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))


def main():
    from legacy_training_guard import check
    check()
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--card',required=True);p.add_argument('--output',required=True);p.add_argument('--resume');p.add_argument('--epochs',type=int,default=2);p.add_argument('--seed',type=int,default=73);p.add_argument('--accumulation',type=int,default=2);p.add_argument('--context',type=int,default=8192);p.add_argument('--lr',type=float,default=1e-4);p.add_argument('--checkpoint-every',type=int,default=20);p.add_argument('--context-profile')
    p.add_argument('--diagnostic',action='store_true');p.add_argument('--diagnostic-steps',type=int);args=p.parse_args()
    if args.diagnostic != bool(args.diagnostic_steps) or (args.diagnostic_steps is not None and args.diagnostic_steps<1):raise ValueError('a step-limited trainer diagnostic must be explicitly labelled diagnostic; formal training cannot use a step cap')
    import torch
    from peft import LoraConfig,PeftModel,get_peft_model
    from transformers import AutoConfig,AutoModelForCausalLM,AutoTokenizer
    from industrial_agent.training.acceptance import require_pretraining_acceptance
    from industrial_agent.training.objectives import encode_decision
    card=json.loads(Path(args.card).read_text());data_bytes=Path(args.data).read_bytes()
    if card.get('status')!='accepted_for_sft' or card.get('split')!='train' or card.get('data_sha256')!=hashlib.sha256(data_bytes).hexdigest():
        raise ValueError('accepted train-only data card and exact data hash required')
    if card.get('verified_episode_count',0)<100:
        raise ValueError('formal SFT requires the specified initial >=100 verified teacher episodes; no silent downgrade to a smoke')
    if args.accumulation<1 or args.epochs<1 or args.context<8192:raise ValueError('invalid formal training configuration')
    if not args.diagnostic:require_pretraining_acceptance('custom',card['data_sha256'],args.context,args.context_profile)
    profile=json.loads(Path(args.context_profile).read_text()) if args.context_profile else None
    out=Path(args.output).resolve()
    if str(out).startswith('/opt/data/private/'):raise ValueError('active training checkpoints require local block storage; export separately')
    out.mkdir(parents=True,exist_ok=bool(args.resume))
    torch.set_num_threads(4);torch.manual_seed(args.seed);random.seed(args.seed)
    tokenizer=AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    rows=[json.loads(line) for line in data_bytes.splitlines()]
    if any(row['split']!='train' for row in rows):raise ValueError('non-train sample')
    samples=[encode_decision(tokenizer,row['messages'],row['completion'],args.context,include_template_suffix=True) for row in rows]
    config={**vars(args),'model_revision':'70d244cc86ccca08cf5af4e1e306ecf908b1ad5e','data_sha256':card['data_sha256'],
            'precision':'bf16','rank':8,'alpha':16,'dropout':0.,'thinking':False,'action_only_labels':True,'sample_count':len(samples),'context_profile_values':profile,
            'loss_normalization':'batch_action_tokens_matching_official_verl','template_suffix_supervised':True}
    immutable_config=out/'configuration.json'
    if immutable_config.exists():
        prior=json.loads(immutable_config.read_text())
        mutable={'resume','diagnostic_steps'} if args.diagnostic else {'resume'}
        if any(prior[k]!=v for k,v in config.items() if k not in mutable):raise ValueError('training configuration changed on resume')
    else:immutable_config.write_text(json.dumps(config,ensure_ascii=False,indent=2))
    model_config=AutoConfig.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    if profile:
        for key,value in profile['model_overrides'].items():setattr(model_config,key,value)
    base=AutoModelForCausalLM.from_pretrained('/opt/industrial-models/Qwen3-1.7B',config=model_config,torch_dtype=torch.bfloat16,attn_implementation='sdpa',local_files_only=True).to('cuda')
    base.config.use_cache=False
    if args.resume:model=PeftModel.from_pretrained(base,Path(args.resume)/'adapter',is_trainable=True)
    else:model=get_peft_model(base,LoraConfig(r=8,lora_alpha=16,target_modules='all-linear',lora_dropout=0.,task_type='CAUSAL_LM'))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False})
    params={k:v for k,v in model.named_parameters() if v.requires_grad}
    if not params or not all('lora_' in k for k in params):raise ValueError('unexpected trainable parameters')
    initial={k:v.detach().cpu().clone() for k,v in params.items()}
    optimizer=torch.optim.AdamW(params.values(),lr=args.lr)
    schedule=[]
    for epoch in range(args.epochs):
        # Match the pinned official single-rank DistributedSampler's default
        # seed=0 and set_epoch(epoch). Model initialization still uses args.seed.
        indices=torch.randperm(len(samples),generator=torch.Generator().manual_seed(epoch)).tolist();schedule+=indices
    cursor=step=0
    if args.resume:
        saved=torch.load(Path(args.resume)/'trainer.pt',map_location='cpu',weights_only=False)
        if saved['data_sha256']!=card['data_sha256']:raise ValueError('resume data mismatch')
        optimizer.load_state_dict(saved['optimizer']);cursor=saved['cursor'];step=saved['step']
        torch.set_rng_state(saved['cpu_rng']);torch.cuda.set_rng_state_all(saved['cuda_rng']);random.setstate(saved['python_rng'])
    start=time.monotonic()
    def event(**data):
        with (out/'training.jsonl').open('a') as f:f.write(json.dumps({'step':step,'cursor':cursor,'seconds':time.monotonic()-start,'peak_vram_bytes':torch.cuda.max_memory_allocated(),'rss_max_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,**data})+'\n')
    if args.resume and (Path(args.resume)/'probe.pt').exists():
        probe=torch.load(Path(args.resume)/'probe.pt',map_location='cpu',weights_only=False);model.eval()
        with torch.no_grad():actual=model(input_ids=torch.tensor([probe['input_ids']],device='cuda'),logits_to_keep=1).logits[:,-1].float().cpu()
        error=float((actual-probe['logits']).abs().max())
        if not torch.allclose(actual,probe['logits'],atol=.05,rtol=.01):raise ValueError('resume model logits do not match saved checkpoint probe')
        event(kind='resume_logits_verified',max_difference=error,restored_optimizer=True,restored_cursor=cursor,restored_rng=True)
    def checkpoint():
        path=out/f'checkpoint_{step:06d}';path.mkdir(exist_ok=False)
        model.save_pretrained(path/'adapter',safe_serialization=True);tokenizer.save_pretrained(path/'adapter')
        torch.save({'optimizer':optimizer.state_dict(),'cursor':cursor,'step':step,'cpu_rng':torch.get_rng_state(),
                    'cuda_rng':torch.cuda.get_rng_state_all(),'python_rng':random.getstate(),'data_sha256':card['data_sha256']},path/'trainer.pt')
        model.eval();probe_ids=samples[0]['input_ids'][-64:]
        with torch.no_grad():probe_logits=model(input_ids=torch.tensor([probe_ids],device='cuda'),logits_to_keep=1).logits[:,-1].float().cpu()
        torch.save({'input_ids':probe_ids,'logits':probe_logits},path/'probe.pt');model.train()
        event(kind='checkpoint',path=str(path))
    model.train();event(kind='start',trainable_parameters=sum(v.numel() for v in params.values()),resumed=bool(args.resume))
    while cursor<len(schedule) and (not args.diagnostic or step<args.diagnostic_steps):
        optimizer.zero_grad(set_to_none=True);batch=schedule[cursor:cursor+args.accumulation];total=0.;tokens=0
        batch_tokens=sum(samples[index]['supervised_tokens'] for index in batch)
        for index in batch:
            sample=samples[index];ids=torch.tensor([sample['input_ids']],device='cuda');n=sample['supervised_tokens']
            assert all(x==-100 for x in sample['labels'][:-n])
            logits=model(input_ids=ids,logits_to_keep=n+1).logits[:,:-1].float()
            labels=torch.tensor(sample['action_ids'],device='cuda')
            loss=torch.nn.functional.cross_entropy(logits.reshape(-1,logits.shape[-1]),labels)
            if not torch.isfinite(loss):raise ValueError('non-finite SFT loss')
            (loss*n/batch_tokens).backward();total+=float(loss.detach())*n/batch_tokens;tokens+=n
            del ids,logits,labels,loss
        norm=torch.nn.utils.clip_grad_norm_(params.values(),1.)
        if not torch.isfinite(norm):raise ValueError('non-finite gradient')
        optimizer.step();step+=1;cursor+=len(batch);torch.cuda.synchronize()
        event(kind='update',loss=total,gradient_norm=float(norm),lr=optimizer.param_groups[0]['lr'],supervised_tokens=tokens)
        if step%args.checkpoint_every==0 or cursor==len(schedule) or (args.diagnostic and step==args.diagnostic_steps):checkpoint()
    changed=sum(not torch.equal(initial[k],v.detach().cpu()) for k,v in params.items())
    if not changed:raise ValueError('no adapter parameter changed')
    event(kind='diagnostic_complete' if args.diagnostic else 'complete',changed_adapter_tensors=changed,only_adapters_trainable=True,prompt_mask_verified=True,formal_training=not args.diagnostic,scheduled_samples=len(schedule),consumed_samples=cursor)
    print(json.dumps({'steps':step,'samples':len(samples),'changed_adapter_tensors':changed,'output':str(out),'diagnostic_only':args.diagnostic,'consumed_samples':cursor}))

if __name__=='__main__':main()
