"""Physical 48,128-input + 1,024-actual-output capacity, never task credit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import time


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--row',type=int,required=True)
    p.add_argument('--profile',required=True);p.add_argument('--output',required=True);p.add_argument('--after-controller-pid',type=int)
    p.add_argument('--gpu',type=int,default=0);a=p.parse_args()
    out=Path(a.output)
    if out.exists():raise ValueError('preserve previous inference probe; choose a new version')
    out.parent.mkdir(parents=True,exist_ok=True)
    while a.after_controller_pid:
        proc=Path('/proc')/str(a.after_controller_pid)
        if not proc.exists() or (proc/'stat').read_text().split()[2]=='Z':break
        if b'continue_v4_pretraining.py' not in (proc/'cmdline').read_bytes():raise ValueError('preceding controller PID identity changed')
        print(json.dumps({'waiting_for_controller':a.after_controller_pid}),flush=True);time.sleep(30)
    free=int(subprocess.check_output(['nvidia-smi','-i',str(a.gpu),'--query-gpu=memory.free','--format=csv,noheader,nounits'],text=True).strip())
    if free<22000:raise RuntimeError('GPU is still occupied; preserve other jobs and reschedule')
    os.environ['CUDA_VISIBLE_DEVICES']=str(a.gpu)
    import torch
    from transformers import AutoConfig,AutoModelForCausalLM,AutoTokenizer
    torch.set_num_threads(4);torch.manual_seed(73)
    profile=json.loads(Path(a.profile).read_text());model_path='/opt/industrial-models/Qwen3-1.7B'
    tokenizer=AutoTokenizer.from_pretrained(model_path,local_files_only=True)
    raw=Path(a.data).read_bytes();row=json.loads(raw.splitlines()[a.row])
    prompt=tokenizer.apply_chat_template(row['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
    target=profile['context']-profile['output_reserve'];extra=target-len(prompt)
    if extra<0:raise ValueError('real prompt cannot be truncated')
    ids=torch.tensor([[tokenizer.pad_token_id]*extra+prompt],device='cuda')
    config=AutoConfig.from_pretrained(model_path,local_files_only=True)
    for key,value in profile['model_overrides'].items():setattr(config,key,value)
    model=AutoModelForCausalLM.from_pretrained(model_path,config=config,torch_dtype=torch.bfloat16,attn_implementation='sdpa',local_files_only=True).to('cuda').eval()
    # EOS stopping is disabled only for this explicitly synthetic capacity probe.
    model.generation_config.eos_token_id=None
    start=time.monotonic()
    with torch.inference_mode():
        generated=model.generate(ids,attention_mask=torch.ones_like(ids),max_new_tokens=profile['output_reserve'],
                                 min_new_tokens=profile['output_reserve'],do_sample=False,eos_token_id=None,
                                 forced_eos_token_id=None,pad_token_id=tokenizer.pad_token_id,use_cache=True)
    torch.cuda.synchronize();count=generated.shape[-1]-ids.shape[-1]
    if count!=profile['output_reserve'] or generated.shape[-1]!=profile['context']:raise ValueError('did not actually generate the full reserved output')
    report={'status':'passed','diagnostic_only':True,'task_success_claimed':False,'profile':profile,'physical_gpu_index':a.gpu,
            'profile_sha256':hashlib.sha256(Path(a.profile).read_bytes()).hexdigest(),
            'data_sha256':hashlib.sha256(raw).hexdigest(),'source_row':a.row,'real_prompt_tokens':len(prompt),
            'synthetic_prefix_tokens':extra,'input_tokens':ids.shape[-1],'actual_output_tokens':count,
            'total_tokens':generated.shape[-1],'eos_stopping_disabled_for_capacity_only':True,'truncation':False,
            'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'peak_reserved_bytes':torch.cuda.max_memory_reserved(),
            'rss_max_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'generation_seconds':time.monotonic()-start,
            'source_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    with out.open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
