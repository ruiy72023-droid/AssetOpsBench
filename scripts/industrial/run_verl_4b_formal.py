"""Draft 4B adapter and gated launcher for the OFFICIAL verl SFT trainer.

No project training loop, optimizer step or loss implementation is used here.
Synthetic diagnostics are kept distinct from accepted industrial training.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
EXPECTED='d62da4950573d7a4b7ef2362337952e7ab59e78d'


def prepare_hf_context_config(out, profile):
    """Use public hf_config_path: Verl's recursive override cannot replace None.

    The pinned upstream recurses into the base Qwen3 rope_scaling=None when
    passed a dict override. A config-only directory lets Transformers construct
    and validate that dict normally; weights/tokenizer remain at the fixed base.
    """
    from transformers import AutoConfig
    base=Path('/opt/data/private/industrial-models/Qwen3-4B/config.json')
    content=json.loads(base.read_text())
    content.update(profile['model_overrides'])
    target=out/'hf_context_config'
    target.mkdir(exist_ok=True)
    encoded=json.dumps(content,ensure_ascii=False,indent=2)+'\n'
    config_file=target/'config.json'
    if config_file.exists() and config_file.read_text()!=encoded:
        raise ValueError('resume HF context config differs; preserve the original run')
    config_file.write_text(encoded)
    config=AutoConfig.from_pretrained(target,local_files_only=True)
    if config.rope_scaling!=profile['model_overrides']['rope_scaling']:
        raise ValueError('Transformers changed the requested RoPE profile')
    (out/'hf_context_config_manifest.json').write_text(json.dumps({
        'base_config_sha256':hashlib.sha256(base.read_bytes()).hexdigest(),
        'context_config_sha256':hashlib.sha256(config_file.read_bytes()).hexdigest(),
        'weights_path':'/opt/data/private/industrial-models/Qwen3-4B',
        'config_only':True,'upstream_modified':False},indent=2))
    return target


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data');parser.add_argument('--card');parser.add_argument('--output',required=True);parser.add_argument('--context',type=int,default=32768);parser.add_argument('--diagnostic',action='store_true');parser.add_argument('--steps',type=int);parser.add_argument('--resume')
    parser.add_argument('--audit-only',action='store_true');parser.add_argument('--capacity-probe',action='store_true');parser.add_argument('--capacity-row',type=int);parser.add_argument('--context-profile');parser.add_argument('--config-name',default='verl_4b_formal_unaccepted');parser.add_argument('--seed',type=int,default=73);parser.add_argument('--diagnostic-samples',type=int,default=32);parser.add_argument('--no-drop-loader',action='store_true');args=parser.parse_args()
    if args.diagnostic or args.capacity_probe or args.audit_only:
        raise ValueError('formal 4B entry does not run diagnostic or audit modes')
    from industrial_agent.training.experiment_4b_formal import require_formal_4b
    experiment = require_formal_4b()
    if (args.context != experiment['context'] or not args.context_profile
        or Path(args.context_profile).resolve() != (ROOT/experiment['context_profile']).resolve()
        or hashlib.sha256(Path(args.context_profile).read_bytes()).hexdigest() != experiment['context_profile_sha256']):
        raise ValueError('formal 4B context/profile differs from accepted experiment')
    import pandas as pd
    import torch
    import verl
    from omegaconf import OmegaConf
    from transformers import AutoTokenizer
    from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset
    allowed_prefixes={Path('/opt/industrial-envs/env-verl').resolve(),Path('/opt/data/private/miniconda3/envs/industrial-verl').resolve()}
    if Path(sys.prefix).resolve() not in allowed_prefixes:
        raise ValueError('use the isolated env-verl or persistent industrial-verl interpreter')
    source=Path('/opt/industrial-upstream/verl-v0.6.1')
    if subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip()!=EXPECTED:raise ValueError('upstream commit mismatch')
    out=Path(args.output).resolve()
    if str(out).startswith('/opt/data/private/'):raise ValueError('active framework checkpoints must be on local block storage; export offline copies')
    out.mkdir(parents=True,exist_ok=bool(args.resume))
    profile=json.loads(Path(args.context_profile).read_text()) if args.context_profile else None
    if profile and args.context!=profile['context']:raise ValueError('context/profile mismatch')
    tokenizer=AutoTokenizer.from_pretrained('/opt/data/private/industrial-models/Qwen3-4B',local_files_only=True)
    if args.capacity_probe and (not args.diagnostic or args.capacity_row is None or not args.data or not profile):raise ValueError('capacity probe needs diagnostic mode, source row/data and explicit profile')
    if args.diagnostic:
        if (args.data or args.card) and not args.capacity_probe:raise ValueError('synthetic diagnostic mode does not consume industrial training data')
        if not args.steps or args.steps<1:raise ValueError('explicit diagnostic update count required')
        if not 1<=args.diagnostic_samples<=32:raise ValueError('invalid diagnostic cardinality')
        rows=[{'messages':[{'role':'system','content':'Synthetic framework compatibility diagnostic only.'},
                           {'role':'user','content':'Return JSON: {"action":"finish"}.'},
                           {'role':'assistant','content':'{"action":"finish"}'}],
               'enable_thinking':False,'episode_id':'synthetic_verl_diagnostic_'+str(i)} for i in range(args.diagnostic_samples)]
        card={'status':'DIAGNOSTIC_ONLY_NOT_INDUSTRIAL_SFT','verified_episode_count':0}
        if args.capacity_probe:
            source=Path(args.data).read_bytes();row=json.loads(source.splitlines()[args.capacity_row])
            if row['split']!='train':raise ValueError('capacity source must be train-only')
            messages=row['messages']+[{'role':'assistant','content':row['completion']}]
            actual=len(tokenizer.apply_chat_template(messages,tokenize=True,enable_thinking=False))
            extra=args.context-actual
            if extra<0:raise ValueError('capacity sample cannot be truncated')
            messages[0]={**messages[0],'content':tokenizer.pad_token*extra+messages[0]['content']}
            if len(tokenizer.apply_chat_template(messages,tokenize=True,enable_thinking=False))!=args.context:raise ValueError('exact boundary length not achieved')
            rows=[{'messages':messages,'enable_thinking':False,'episode_id':'capacity_repeat_'+str(i)} for i in range(32)]
            card.update(status='CAPACITY_DIAGNOSTIC_ONLY_REAL_SOURCE_PLUS_SYNTHETIC_PREFIX',source_sha256=hashlib.sha256(source).hexdigest(),source_row=args.capacity_row,source_length=actual,synthetic_prefix_tokens=extra)
    else:
        if args.steps:raise ValueError('formal training uses accepted dataset/epochs, not a diagnostic step limit')
        if not args.data or not args.card:raise ValueError('formal SFT requires accepted exact train JSONL and card')
        raw=Path(args.data).read_bytes();card=json.loads(Path(args.card).read_text())
        if (card.get('status')!='accepted_for_sft' or card.get('split')!='train'
            or card.get('verified_episode_count',0)<100 or card.get('missing_groups')
            or card.get('data_sha256')!=hashlib.sha256(raw).hexdigest()):raise ValueError('industrial training data gate not passed')
        if not args.audit_only:
            if (Path(args.data).resolve() != (ROOT/experiment['training_data']).resolve()
                or Path(args.card).resolve() != (ROOT/experiment['data_card']).resolve()
                or args.config_name != experiment['sft_config']
                or args.seed not in experiment.get('training_seeds',[73,74,75])):
                raise ValueError('formal 4B inputs/config differ from accepted experiment')
        samples=[json.loads(line) for line in raw.splitlines()]
        if any(row['split']!='train' or any(m['role']=='assistant' for m in row['messages']) for row in samples):raise ValueError('unexpected split or assistant text inside the observation prompt')
        rows=[{'messages':row['messages']+[{'role':'assistant','content':row['completion']}],
               'enable_thinking':False,'episode_id':row['episode_id']} for row in samples]
    parquet=out/'train.parquet'
    if not parquet.exists():pd.DataFrame(rows).to_parquet(parquet,index=False)
    else:
        # Recreate in memory, rather than replacing an existing checkpoint input.
        if pd.read_parquet(parquet)['episode_id'].tolist()!=[row['episode_id'] for row in rows]:raise ValueError('resume data identity mismatch')
    config=OmegaConf.create({'max_length':args.context,'truncation':'error','pad_mode':'no_padding'})
    dataset=MultiTurnSFTDataset(str(parquet),tokenizer,config)
    lengths=[];supervised=[];suffix_variants={}
    for index,row in enumerate(rows):
        sample=dataset[index];ids=sample['input_ids'].tolist();mask=sample['loss_mask'].tolist()
        prompt=tokenizer.apply_chat_template(row['messages'][:-1],tokenize=True,add_generation_prompt=True,enable_thinking=False)
        if ids[:len(prompt)]!=prompt or any(mask[:len(prompt)]) or not any(mask[len(prompt):]):raise ValueError('official dataset action mask/prompt alignment failed')
        if not args.diagnostic and len(prompt)+profile['output_reserve']>args.context:raise ValueError('inference output reserve overflow; do not drop or truncate samples')
        expected=tokenizer.encode(row['messages'][-1]['content'],add_special_tokens=False)+[tokenizer.eos_token_id]
        if ids[len(prompt):len(prompt)+len(expected)]!=expected:raise ValueError('official action tokenization differs from custom action+EOS')
        suffix=ids[len(prompt)+len(expected):]
        suffix_variants[str(suffix)]=suffix_variants.get(str(suffix),0)+1
        if any(not x for x in mask[len(prompt):len(prompt)+len(expected)]):raise ValueError('official action token masked out')
        lengths.append(len(ids));supervised.append(sum(mask))
    report={'framework':'verl','upstream_commit':EXPECTED,'diagnostic_only':args.diagnostic,
            'dataset_sha256':hashlib.sha256(parquet.read_bytes()).hexdigest(),'samples':len(rows),'maximum_length':max(lengths),
            'context':args.context,'prompt_mask_verified':True,'minimum_supervised_tokens':min(supervised),
            'train_only':not args.diagnostic,'accepted_card':card,'context_profile':profile,
            'official_trailing_tokens_beyond_custom_action_eos':suffix_variants,'audit_only':args.audit_only}
    (out/('data_audit_resume.json' if args.resume else 'data_audit.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2))
    if args.audit_only:
        print(json.dumps({'official_dataset_audit':report},ensure_ascii=False));return
    command=[sys.executable,'-m','torch.distributed.run','--standalone','--nnodes=1','--nproc_per_node=2',
             '-m','verl.trainer.sft_trainer','--config-path',str(ROOT/'configs/industrial'),'--config-name',args.config_name,
             'data.train_files='+str(parquet),'data.max_length='+str(args.context),'data.max_token_len_per_gpu='+str(args.context//2),
             'trainer.default_local_dir='+str(out/'checkpoints')]
    if not args.diagnostic:
        index=command.index('-m', 3)
        command[index:index+2]=[str(ROOT/'scripts/industrial/verl_4b_formal_entry.py')]
    command+=['trainer.seed='+str(args.seed)]
    if not args.diagnostic:command+=['trainer.experiment_name=verl_4b_controlled_seed'+str(args.seed)]
    if args.diagnostic:command+=['trainer.total_training_steps='+str(args.steps),'trainer.save_freq=1']
    if args.capacity_probe:command+=['data.train_batch_size=1','trainer.save_freq=20']
    if profile:
        command+=['model.hf_config_path='+str(prepare_hf_context_config(out,profile))]
    if args.resume:command+=['trainer.resume_mode=resume_path','trainer.resume_from_path='+str(Path(args.resume).resolve())]
    (out/('launch_resume.json' if args.resume else 'launch.json')).write_text(json.dumps({'command':command,'framework':'verl','diagnostic_only':args.diagnostic},indent=2))
    print(json.dumps({'official_verl_command':command,'audit':report},ensure_ascii=False),flush=True)
    result=subprocess.run(command,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src')+os.pathsep+os.environ.get('PYTHONPATH',''),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','WANDB_MODE':'disabled','UCX_VFS_ENABLE':'n','FLASH_ATTENTION_DETERMINISTIC':'1','CUBLAS_WORKSPACE_CONFIG':':4096:8'})
    raise SystemExit(result.returncode)


if __name__=='__main__':main()
