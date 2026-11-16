"""Export actual SP2 LoRA tensors; verify placement, config and PEFT loading.

Diagnostic exports stay diagnostic. Formal exports require the accepted 4B
experiment and an exact source configuration. No diagnostic initializes SFT.
"""
import argparse,json,sys
from pathlib import Path
from types import SimpleNamespace
import torch,yaml
from local_4b_identity import ROOT,REVISION,MODEL,sha,version


def main():
    p=argparse.ArgumentParser();p.add_argument('--checkpoint',required=True);p.add_argument('--config',required=True);p.add_argument('--output',required=True);p.add_argument('--diagnostic',action='store_true');a=p.parse_args()
    sys.path.insert(0,str(ROOT/'src'));checkpoint=Path(a.checkpoint).resolve();out=Path(a.output).resolve()
    cfg_path=Path(a.config).resolve();cfg=yaml.safe_load(cfg_path.read_text())
    assert cfg['model']['path']==str(MODEL) and cfg['model']['lora_rank']==8 and cfg['model']['lora_alpha']==16
    assert set(cfg['model']['target_modules'])=={'q_proj','v_proj'} and cfg['engine']['ulysses_sequence_parallel_size']==2
    if not a.diagnostic:
        from industrial_agent.training.experiment_4b_formal import require_formal_4b
        experiment=require_formal_4b();assert cfg_path==ROOT/'configs/industrial'/(experiment['sft_config']+'.yaml')
        assert checkpoint.parent.parent==Path(experiment['formal_run_path'])
    assert json.loads((checkpoint/'fsdp_config.json').read_text())['world_size']==2
    files=[checkpoint/f'model_world_size_2_rank_{r}.pt' for r in [0,1]]
    out.mkdir(parents=True,exist_ok=False);torch.set_num_threads(4)
    source_files={str(f):sha(f) for f in files+[cfg_path,Path(__file__)]}
    (out/'plan.json').write_text(json.dumps({'status':'frozen_before_export','diagnostic_only':a.diagnostic,'checkpoint':str(checkpoint),'source_files':source_files,'rank':8,'alpha':16,'targets':['q_proj','v_proj'],'peft_load_tensor_comparison':'exact'},indent=2)+'\n')
    (out/'driver_source.py').write_bytes(Path(__file__).read_bytes())
    states=[torch.load(f,map_location='cpu',weights_only=False,mmap=True) for f in files]
    keys=sorted(k for k in states[0] if 'lora_' in k)
    assert len(keys)==144 and keys==sorted(k for k in states[1] if 'lora_' in k)
    from verl.model_merger.fsdp_model_merger import FSDPModelMerger
    from verl.model_merger.base_model_merger import BaseModelMerger
    merger=object.__new__(FSDPModelMerger);merger.config=SimpleNamespace(target_dir=str(out))
    tensors={}
    for key in keys:
        x,y=states[0][key],states[1][key]
        assert x.shape==y.shape and x.placements==y.placements and len(x.placements)==1
        local=[t.to_local().detach().cpu() for t in [x,y]]
        assert all(t.dtype==torch.bfloat16 and torch.isfinite(t).all() for t in local)
        if x.placements[0].is_replicate():assert torch.equal(*local)
        merged=merger._merge_by_placement(local,x.placements[0])
        assert tuple(merged.shape)==tuple(x.shape),key
        tensors[key]=merged
    expected={k.replace('.default.weight','.weight'):v.clone() for k,v in tensors.items()}
    adapter=Path(merger.save_lora_adapter(tensors));assert not tensors
    adapter_config=adapter/'adapter_config.json';original=adapter_config.read_bytes()
    (out/'official_adapter_config_before_binding.json').write_bytes(original)
    content=json.loads(original);assert content['r']==8 and content['lora_alpha']==0 and set(content['target_modules'])=={'q_proj','v_proj'}
    # Pinned official exporter explicitly leaves alpha=0 for callers to bind.
    content.update(lora_alpha=cfg['model']['lora_alpha'],base_model_name_or_path=str(MODEL),revision=REVISION,task_type='CAUSAL_LM',inference_mode=True)
    adapter_config.write_text(json.dumps(content,indent=2,sort_keys=True)+'\n')
    from safetensors.torch import load_file
    actual=load_file(adapter/'adapter_model.safetensors');assert actual.keys()==expected.keys()
    assert all(torch.equal(actual[k],expected[k]) for k in expected)
    # Materialize an uninitialized CPU architecture from meta. Leaving its
    # base on meta lets PEFT move loaded adapters back to meta and lose their
    # values. No base inference or GPU allocation is performed by this check.
    from transformers import AutoConfig,AutoModelForCausalLM
    from peft import PeftModel,get_peft_model_state_dict
    hf=AutoConfig.from_pretrained(MODEL,local_files_only=True)
    with torch.device('meta'):base=AutoModelForCausalLM.from_config(hf,torch_dtype=torch.bfloat16)
    base.to_empty(device='cpu')
    loaded=PeftModel.from_pretrained(base,str(adapter),is_trainable=False,low_cpu_mem_usage=True,autocast_adapter_dtype=False,device_map={'':'cpu'})
    loaded_state=get_peft_model_state_dict(loaded)
    assert loaded_state.keys()==actual.keys()
    assert all(not loaded_state[k].is_meta and torch.equal(loaded_state[k].cpu(),actual[k]) for k in actual)
    sources=source_files
    import inspect
    for cls in [FSDPModelMerger,BaseModelMerger]:
        path=Path(inspect.getfile(cls));sources[str(path)]=sha(path)
    report={'status':'passed','model':'Qwen/Qwen3-4B','revision':REVISION,'checkpoint':str(checkpoint),'diagnostic_only':a.diagnostic,
            'adapter':str(adapter),'adapter_files':{f.name:sha(f) for f in adapter.iterdir() if f.is_file()},'adapter_policy_version':version(adapter),
            'adapter_tensors':len(actual),'source_shards_and_exported_tensors_exact':True,'actual_peft_cpu_architecture_load_exact':True,
            'alpha_binding':'Pinned official exporter leaves alpha=0; bound to exact source config alpha16, rank8 and q/v targets.',
            'source_files':sources,'formal_sft_initializer':False}
    (out/'export_report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['status','adapter','adapter_tensors','diagnostic_only']}))
if __name__=='__main__':main()
