"""Apply the final-view selection rule with source-known cap failures retained.

This freezes the SFT checkpoint choice only. Final method/test scope is a
separate decision; no test is launched by this script.
"""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_4b_identity import ROOT,REVISION,sha,version
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.training.experiment_4b_formal import require_formal_4b

def main():
    p=argparse.ArgumentParser();p.add_argument('--dev',action='append',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    experiment=require_formal_4b();expected=experiment['checkpoint_selection']['candidates_global_steps']
    assert len(a.dev)==len(expected)==2
    candidates=[];frozen={str(Path(__file__).resolve()):sha(__file__)}
    for name in a.dev:
        path=Path(name).resolve();summary=json.loads(path.read_text());plan_path=path.parent/'plan.json';plan=json.loads(plan_path.read_text())
        assert summary['status']=='completed_original_dev42' and summary['split']=='dev' and summary['model_kind']=='sft_adapter'
        assert summary['n']==42 and summary['test_tasks_evaluated']==0 and summary['revision']==REVISION
        assert summary['evaluation_protocol_sha256']==experiment['evaluation_protocol_sha256']
        assert summary['plan_sha256']==sha(plan_path) and plan['model_kind']=='sft_adapter'
        assert summary['evaluation_protocol_sha256']==plan['evaluation_protocol_sha256']
        assert len(summary['results'])==42 and len({r['task_id'] for r in summary['results']})==42
        assert all(not r['error'] and not r['inflight'] and not r['budget'].get('unknown_usage_calls') and not r.get('stop_reasons',[]) and (not r.get('provider_failures') or r.get('known_output_length_quality_failure')) for r in summary['results'])
        for f,h in plan['frozen_files'].items():assert sha(f)==h;frozen[f]=h
        adapter=Path(plan['adapter']);export=adapter.parent/'export_report.json';exported=json.loads(export.read_text())
        assert exported['status']=='passed' and exported['diagnostic_only'] is False
        checkpoint=Path(exported['checkpoint']);step=int(checkpoint.name.removeprefix('global_step_'))
        assert checkpoint.parent.parent==Path(experiment['formal_run_path']) and step in expected
        assert exported['adapter_policy_version']==plan['policy_version']==version(adapter)
        assert exported['revision']==REVISION
        for f in [path,plan_path,export]:frozen[str(f)]=sha(f)
        rejected=sum(r['gateway_or_dispatch_rejections'] for r in summary['results'])
        key=(-summary['success_count'],summary['illegal_proposals'],summary['tokens'],step)
        candidates.append({'step':step,'adapter':str(adapter),'policy_version':plan['policy_version'],
                           'success_count':summary['success_count'],'illegal_proposals':summary['illegal_proposals'],
                           'gateway_or_dispatch_rejections':rejected,'tokens':summary['tokens'],
                           'selection_key':list(key),'dev_summary':str(path)})
    assert sorted(c['step'] for c in candidates)==sorted(expected)
    winner=min(candidates,key=lambda c:tuple(c['selection_key']))
    out=Path(a.output).resolve();assert out.is_relative_to((ROOT/'artifacts/industrial').resolve()) and not out.exists()
    out.parent.mkdir(parents=True,exist_ok=True)
    result={'status':'sft_checkpoint_selected_before_method_scope_decision','experiment_id':experiment['experiment_id'],
            'evaluation_protocol_sha256':experiment['evaluation_protocol_sha256'],
            'selection_rule':experiment['checkpoint_selection']['rule'],'candidates':candidates,
            'selected':winner,'allowed_test_policy_versions':[], 'selected_sft_policy_version':winner['policy_version'], 'final_method_scope_frozen':False,
            'frozen_files':frozen,'test_tasks_evaluated':0,'diagnostic_checkpoint_allowed':False}
    with out.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'status':result['status'],'selected_step':winner['step'],'test_tasks_evaluated':0}))

if __name__=='__main__':main()
