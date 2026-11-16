"""P00 diagnostic only: fixed-revision H1 LoRA, masked actions, save/reload.

This is not SFT on industrial task data and does not establish task improvement.
"""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import resource
import time

import torch
from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer
from peft import LoraConfig, PeftModel, get_peft_model


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while b := f.read(8 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--steps", type=int, default=20)
    p.add_argument("--sequence", type=int, default=8192)
    p.add_argument('--context-profile')
    p.add_argument('--sample-data')
    p.add_argument('--sample-row',type=int)
    args = p.parse_args()
    out = Path(args.output); out.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(4)
    torch.manual_seed(42)
    started = time.monotonic()
    def event(**data):
        data.update(seconds=time.monotonic()-started, rss_max_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            allocated=torch.cuda.memory_allocated(), reserved=torch.cuda.memory_reserved(), peak_allocated=torch.cuda.max_memory_allocated(), peak_reserved=torch.cuda.max_memory_reserved())
        with (out/"resources.jsonl").open("a") as f: f.write(json.dumps(data)+"\n")
        print(json.dumps(data), flush=True)
    weights = sorted(Path(args.model).glob("*.safetensors"))
    expected = {"model-00001-of-00002.safetensors": "169ad53ec313c3a34b06c0809216e4fc072cce444a5d4ff2b59690d064130ed5",
                "model-00002-of-00002.safetensors": "912becff8d60672aa8628ef08c05898d9adf17c2ad4ae3caf99b065622fdeff9"}
    assert len(weights) == 2
    for w in weights:
        assert sha(w) == expected[w.name], "download hash mismatch: " + w.name
    event(stage="weight_hashes_verified", revision="70d244cc86ccca08cf5af4e1e306ecf908b1ad5e")
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    config=AutoConfig.from_pretrained(args.model,local_files_only=True)
    profile=json.loads(Path(args.context_profile).read_text()) if args.context_profile else None
    if profile:
        for key,value in profile['model_overrides'].items():setattr(config,key,value)
        (out/'context_profile.json').write_text(json.dumps(profile,indent=2))
    if args.sequence>config.max_position_embeddings:raise ValueError('sequence exceeds explicit position configuration')
    model = AutoModelForCausalLM.from_pretrained(args.model, config=config, torch_dtype=torch.bfloat16, attn_implementation="sdpa", local_files_only=True).to("cuda")
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=8, lora_alpha=16, target_modules="all-linear", lora_dropout=0.0, task_type="CAUSAL_LM"))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    trainables = {n:p for n,p in model.named_parameters() if p.requires_grad}
    assert trainables and all("lora_" in n for n in trainables)
    initial = {n:p.detach().cpu().clone() for n,p in trainables.items()}
    prompt = tokenizer.apply_chat_template([{"role":"user","content":"Synthetic environment diagnostic. Return an industrial coordinator action."}],tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
    action = tokenizer.encode('{"action":"finish","task_id":"synthetic_probe","state_version":0}', add_special_tokens=False)
    if args.sample_data:
        if args.sample_row is None:raise ValueError('explicit source row required')
        row=json.loads(Path(args.sample_data).read_text().splitlines()[args.sample_row])
        real_prompt=tokenizer.apply_chat_template(row['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
        action=tokenizer.encode(row['completion'],add_special_tokens=False)+[tokenizer.eos_token_id]
        padding=args.sequence-len(real_prompt)-len(action)
        if padding<0:raise ValueError('real sample must not be truncated')
        context=[tokenizer.pad_token_id]*padding+real_prompt
        event(stage='real_sample_preserved',sample_row=args.sample_row,prompt_tokens=len(real_prompt),action_tokens=len(action),synthetic_prefix_tokens=padding,data_sha256=sha(args.sample_data))
    else:context = (prompt * (args.sequence // len(prompt)+1))[:args.sequence-len(action)]
    ids = torch.tensor([context+action],device="cuda")
    labels = ids.clone(); labels[:,:len(context)] = -100
    assert (labels[:,:len(context)] == -100).all() and (labels[:,len(context):] >= 0).all()
    optimizer = torch.optim.AdamW(trainables.values(),lr=1e-4)
    event(stage="loaded", sequence=ids.shape[-1], supervised_action_tokens=len(action), trainable_parameters=sum(p.numel() for p in trainables.values()))
    model.train()
    for step in range(args.steps):
        optimizer.zero_grad(set_to_none=True)
        # Only action predictions require vocabulary logits. Keep the full
        # context attention while avoiding an 8192 x vocab diagnostic tensor.
        logits = model(input_ids=ids,logits_to_keep=len(action)+1).logits[:,:-1]
        loss = torch.nn.functional.cross_entropy(logits.float().reshape(-1,logits.shape[-1]),labels[:,-len(action):].reshape(-1))
        assert torch.isfinite(loss)
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(trainables.values(),1.0)
        assert torch.isfinite(norm) and norm > 0
        optimizer.step(); torch.cuda.synchronize()
        event(stage="update",step=step+1,loss=float(loss.detach()),gradient_norm=float(norm))
    changed = sum(not torch.equal(initial[n], p.detach().cpu()) for n,p in trainables.items())
    assert changed
    short = ids[:,-128:]
    model.eval()
    with torch.no_grad(): reference = model(input_ids=short,logits_to_keep=1).logits[:,-1].float().cpu()
    model.save_pretrained(out/"adapter",safe_serialization=True)
    tokenizer.save_pretrained(out/"adapter")
    torch.save({"optimizer":optimizer.state_dict(),"rng":torch.get_rng_state(),"cuda_rng":torch.cuda.get_rng_state_all(),"steps":args.steps},out/"optimizer_rng.pt")
    del model, optimizer, trainables, initial, loss, logits
    gc.collect();torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(args.model,config=config,torch_dtype=torch.bfloat16,attn_implementation="sdpa",local_files_only=True).to("cuda")
    restored = PeftModel.from_pretrained(base,out/"adapter",is_trainable=True); restored.eval()
    with torch.no_grad(): actual = restored(input_ids=short,logits_to_keep=1).logits[:,-1].float().cpu()
    difference=float((reference-actual).abs().max())
    assert torch.allclose(reference,actual,atol=0.05,rtol=0.01),difference
    # Reload real optimizer/RNG and perform a further long-sequence update.
    restored.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False})
    restored.config.use_cache=False
    restored_params={n:p for n,p in restored.named_parameters() if p.requires_grad}
    optimizer=torch.optim.AdamW(restored_params.values(),lr=1e-4)
    saved=torch.load(out/'optimizer_rng.pt',map_location='cpu',weights_only=False)
    optimizer.load_state_dict(saved['optimizer']);torch.set_rng_state(saved['rng']);torch.cuda.set_rng_state_all(saved['cuda_rng'])
    restored.train();optimizer.zero_grad(set_to_none=True)
    logits=restored(input_ids=ids,logits_to_keep=len(action)+1).logits[:,:-1]
    loss=torch.nn.functional.cross_entropy(logits.float().reshape(-1,logits.shape[-1]),labels[:,-len(action):].reshape(-1))
    loss.backward();norm=torch.nn.utils.clip_grad_norm_(restored_params.values(),1.)
    assert torch.isfinite(loss) and torch.isfinite(norm)
    optimizer.step();torch.cuda.synchronize()
    event(stage='resumed_update',step=saved['steps']+1,loss=float(loss.detach()),gradient_norm=float(norm),optimizer_rng_restored=True)
    summary={"stage":"complete","diagnostic_only":True,"steps":args.steps,"sequence":args.sequence,"changed_adapter_tensors":changed,"reload_max_logit_difference":difference,"only_adapter_trainable":True,"prompt_mask_verified":True,"h2_tested":False,'optimizer_rng_resume_update_verified':True,'real_source_row':args.sample_row,'context_profile':profile}
    event(**summary)
    (out/"summary.json").write_text(json.dumps(summary,indent=2))


if __name__ == "__main__":
    main()
