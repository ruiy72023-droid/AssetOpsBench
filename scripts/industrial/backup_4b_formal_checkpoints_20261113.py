"""Read back complete immutable native checkpoints for the accepted 4B run."""
import argparse,json,os,shutil,sys,time
from pathlib import Path
from local_4b_identity import ROOT,sha
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.training.experiment_4b_formal import require_formal_4b

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);a=parser.parse_args()
    experiment=require_formal_4b();run=Path(experiment['formal_run_path']);out=Path(a.output).resolve()
    assert out.is_relative_to(ROOT/'artifacts/industrial') and not out.exists()
    out.mkdir(parents=True,exist_ok=False)
    plan={'status':'frozen_before_backup','experiment_id':experiment['experiment_id'],'run':str(run),
          'steps':experiment['checkpoint_selection']['candidates_global_steps'],'driver_sha256':sha(__file__),
          'deadline_hours':24,'checkpoint_mutation_permitted':False}
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    results=[];deadline=time.monotonic()+24*3600
    for step in plan['steps']:
        checkpoint=run/'checkpoints'/f'global_step_{step}'
        required=[f'{kind}_world_size_2_rank_{rank}.pt' for kind in ['model','optim','extra'] for rank in [0,1]]
        required+=['data_0.pt','fsdp_config.json','huggingface/config.json','huggingface/tokenizer_config.json']
        while True:
            tracker=run/'checkpoints/latest_checkpointed_iteration.txt'
            try:ready=int(tracker.read_text())>=step and all((checkpoint/name).is_file() for name in required)
            except (OSError,ValueError):ready=False
            if ready:break
            assert time.monotonic()<deadline,'checkpoint deadline reached; no incomplete backup published'
            time.sleep(15)
        assert json.loads((checkpoint/'fsdp_config.json').read_text())['world_size']==2
        dest=out/checkpoint.name;dest.mkdir(exist_ok=False);files={}
        for source in sorted(checkpoint.rglob('*')):
            assert not source.is_symlink(),source
            if not source.is_file():continue
            relative=source.relative_to(checkpoint);target=dest/relative;target.parent.mkdir(parents=True,exist_ok=True)
            before=source.stat();digest=sha(source);shutil.copyfile(source,target)
            assert sha(target)==digest and sha(source)==digest
            after=source.stat();assert (before.st_size,before.st_mtime_ns)==(after.st_size,after.st_mtime_ns),'checkpoint changed during backup'
            files[str(relative)]={'sha256':digest,'bytes':after.st_size}
        report={'status':'verified_complete_formal_checkpoint','experiment_id':experiment['experiment_id'],
                'global_step':step,'source':str(checkpoint),'files':files,'all_files_read_back':True,
                'includes_model_optimizer_rng_scheduler_and_loader':True,'bytes':sum(f['bytes'] for f in files.values())}
        path=dest/'persistent_backup.json';path.write_text(json.dumps(report,indent=2)+'\n')
        results.append({'global_step':step,'report':str(path),'sha256':sha(path)})
        print(json.dumps({'global_step':step,'status':report['status'],'bytes':report['bytes']}),flush=True)
    # Freeze completed launch/audit inputs after all accepted checkpoints exist.
    provenance=out/'training_provenance';provenance.mkdir()
    frozen={}
    for name in ['launch.json','data_audit.json','train.parquet','hf_context_config_manifest.json']:
        source=run/name;target=provenance/name;shutil.copyfile(source,target);assert sha(source)==sha(target);frozen[name]=sha(target)
    report={'status':'verified_all_formal_checkpoints','experiment_id':experiment['experiment_id'],
            'plan_sha256':sha(out/'plan.json'),'checkpoints':results,'provenance_sha256':frozen}
    (out/'result.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':main()
