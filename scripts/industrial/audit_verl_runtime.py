"""Measured upstream imports and CUDA kernels, without claiming training."""
import argparse
import importlib
import importlib.metadata
import json
from pathlib import Path
import traceback


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    import torch
    result={'versions':{},'imports':{},'gpu':{'available':torch.cuda.is_available(),'count':torch.cuda.device_count(),'cuda':torch.version.cuda},'formal_training_completed':False}
    for name in ['verl','torch','transformers','peft','vllm','ray','tensordict','torchdata','flash-attn']:
        try:result['versions'][name]=importlib.metadata.version(name)
        except Exception as error:result['versions'][name]=type(error).__name__
    modules=['verl.trainer.sft_trainer','verl.workers.engine.fsdp.transformer_impl','verl.workers.roles.utils.losses','verl.experimental.agent_loop.agent_loop','verl.workers.rollout.vllm_rollout.vllm_async_server']
    for name in modules:
        try:importlib.import_module(name);result['imports'][name]={'ok':True}
        except Exception as error:result['imports'][name]={'ok':False,'kind':type(error).__name__,'reason':str(error),'traceback':traceback.format_exc()}
    try:
        x=torch.randn(128,128,device='cuda',dtype=torch.bfloat16,requires_grad=True);(x@x).float().square().mean().backward();torch.cuda.synchronize()
        result['gpu'].update(name=torch.cuda.get_device_name(),bf16_backward_finite=bool(torch.isfinite(x.grad).all()))
        from flash_attn import flash_attn_func
        q=torch.randn(1,16,2,64,device='cuda',dtype=torch.bfloat16,requires_grad=True);k=q.detach().clone().requires_grad_();v=q.detach().clone().requires_grad_()
        flash_attn_func(q,k,v,causal=True).float().square().mean().backward();torch.cuda.synchronize()
        result['gpu']['flash_attention_backward_finite']=bool(torch.isfinite(q.grad).all())
    except Exception as error:result['gpu']['error']={'kind':type(error).__name__,'reason':str(error),'traceback':traceback.format_exc()}
    result['passed']=all(value['ok'] for value in result['imports'].values()) and result['gpu'].get('bf16_backward_finite',False) and result['gpu'].get('flash_attention_backward_finite',False)
    Path(args.output).write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
