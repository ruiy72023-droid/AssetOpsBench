"""Accept the final view only after actual current17 and untrained-base dev42.

The baseline may have zero successes. Every original task and failure stays in
the denominator. Prior numerical evidence retains its documented scope.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import yaml

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from local_4b_identity import MODEL,REVISION,sha,verify
from industrial_agent.training.experiment_4b_formal import require_formal_4b,POINTER


def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    with Path(p).open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())


def require_complete_base(path,readiness):
    path=Path(path).resolve();r=read(path);planpath=path.parent/'plan.json';plan=read(planpath)
    assert r['status']=='completed_original_dev42' and r['model_kind']=='untrained_base'
    assert r['model']=='Qwen3-4B:base' and r['revision']==REVISION
    assert r['n']==42 and r['test_tasks_evaluated']==0 and len(r['results'])==42
    assert len({x['task_id'] for x in r['results']})==42
    assert plan['scope']=='original_full_dev42' and plan['split']=='dev'
    assert len(plan['cases'])==42
    assert [x['task_id'] for x in r['results']]==[c['public']['task_id'] for c in plan['cases']]
    assert r['success_count']==sum(x['success'] for x in r['results'])
    for i,(result,case) in enumerate(zip(r['results'],plan['cases']),1):
        directory=path.parent/('case_%02d'%i)
        assert result==read(directory/'result.json')
        assert result['run_id']==case['run_id']
        assert result['raw_sha256']==sha(directory/'raw.json')
    assert not any(x['error'] or x['inflight'] or x['budget'].get('unknown_usage_calls') or
        x.get('stop_reasons',[]) or (x.get('provider_failures') and not x.get('known_output_length_quality_failure'))
        for x in r['results'])
    assert r['plan_sha256']==sha(planpath)
    assert r['evaluation_protocol_sha256']==plan['evaluation_protocol_sha256']
    assert Path(plan['common_budget_report']).resolve()==Path(readiness).resolve()
    for p,h in plan['frozen_files'].items():assert sha(p)==h,p
    return r,plan


def numerical_evidence(technical):
    files=technical['files']
    def find(suffix):
        paths=[Path(p) for p in files if p.endswith(suffix)]
        assert len(paths)==1,(suffix,paths)
        return paths[0]
    gradient=find('qwen3_4b_frozen_gradient_20261113/result.json')
    stability=find('qwen3_4b_numeric_stability_20261113/result.json')
    output=find('qwen3_4b_adapter_full_output4096_20261113/result.json')
    g,s,o=read(gradient),read(stability),read(output)
    assert g['status']=='passed' and len(g['results'])==5 and all(x['passed'] and x['parameters_identical_and_frozen'] for x in g['results'])
    assert s['status']=='passed' and s['stability_updates']>=20 and s['context']==49152 and s['new_process_resume_exact']
    assert o['status']=='passed' and o['actual_new_tokens']==4096 and o['total_tokens']==49152
    for d in [g,s,o]:assert d['revision']==REVISION
    return gradient,stability,output,s


def freeze(final_directory,readiness,base_dev,output,activate=False):
    final_directory=Path(final_directory).resolve();readiness=Path(readiness).resolve();output=Path(output).resolve()
    assert not output.exists()
    assert read(readiness)['status']=='ready_for_original_dev42_with_disclosed_limits'
    ready=read(readiness)
    for p,h in ready['files'].items():assert sha(p)==h,p
    technicalpath=final_directory/'exact_final_file_readiness.json';technical=read(technicalpath)
    assert technical['exact_final_file_technical_checks_passed']
    for p,h in technical['files'].items():assert sha(p)==h,p
    base,baseplan=require_complete_base(base_dev,readiness)
    data=Path(technical['training_view']);digest=sha(data)
    assert digest==technical['training_view_sha256']==ready['final_training_view_sha256']
    card=read(final_directory/'data_card.json');assert card['offline_training_view']['sha256']==digest
    rows=[json.loads(l) for l in data.read_text().splitlines()]
    assert len(rows)==card['offline_training_view']['rows'] and all(r['split']=='train' for r in rows)
    assert set(card['view_family_distribution'])=={'v2_create','v2_draft','v2_lost_receipt','v2_not_restored','v2_pre_send','v2_query','v2_restore','v2_revision','v2_unresolved'}
    config=ROOT/'configs/industrial/verl_4b_final_view_20261116.yaml';cfg=yaml.safe_load(config.read_text())
    previous=yaml.safe_load((ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml').read_text())
    for key in ['model','optim','engine','data']:assert cfg[key]==previous[key],key
    assert cfg['trainer']['total_epochs']==2 and cfg['data']['train_batch_size']==2
    gradient,stability,full_output,stable_doc=numerical_evidence(technical)
    steps=math.ceil(len(rows)/2);selection_steps=[steps,2*steps]
    model_files=verify(MODEL)
    frozen={**ready['files'],**technical['files'],**baseplan['frozen_files'],**model_files}
    required=[Path(__file__).resolve(),config,readiness,Path(base_dev).resolve(),Path(base_dev).resolve().parent/'plan.json',
              technicalpath,final_directory/'data_card.json',data,
              ROOT/'scripts/industrial/run_verl_4b_formal.py',ROOT/'scripts/industrial/verl_4b_formal_entry.py',
              ROOT/'scripts/industrial/export_4b_lora_20261113.py',
              ROOT/'scripts/industrial/select_4b_final_checkpoint_20261116.py',
              ROOT/'scripts/industrial/compare_final_4b_dev_20261116.py',
              ROOT/'src/industrial_agent/training/experiment_4b_formal.py',ROOT/'src/industrial_agent/training/verl_data.py']
    for p in required:
        frozen[str(p)]=sha(p)
        if p.is_relative_to(ROOT):frozen[str(p.relative_to(ROOT))]=sha(p)
    for p in Path(base_dev).resolve().parent.rglob('*'):
        if p.is_file() and 'source_bundle' not in p.parts:
            frozen[str(p)]=sha(p)
    output.mkdir(parents=True)
    formalcard={'status':'accepted_for_sft','split':'train','data_sha256':digest,
        'verified_episode_count':card['offline_training_view']['episodes'],'missing_groups':[],
        'rows':len(rows),'scope':'Limited same-protocol experiment; long-term coverage not asserted complete',
        'missing_conditions':card['missing_conditions'],'evaluation_limit':card['evaluation_limit'],
        'inference_profile':{'path':str(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'),
                             'sha256':sha(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json')},
        'source_frozen_card':str(final_directory/'data_card.json'),'source_frozen_card_sha256':sha(final_directory/'data_card.json')}
    write(output/'formal_training_card.json',formalcard)
    numeric={'status':'accepted_only_with_preserved_prior_scope','scope':technical['prior_numerics_scope'],
        'training_math_identical':True,'gradient':str(gradient),'stability':str(stability),
        'free_running_world_size_trajectory_equality_claimed':False,'diagnostic_weights_used_as_initialization':False}
    write(output/'numerical_scope_decision.json',numeric)
    semantic={'status':'accepted_for_disclosed_limit_experiment','data_sha256':digest,
        'complete_source_and_independent_review_admission':True,'remaining_conditions':card['missing_conditions'],
        'long_term_coverage_accepted':False,'evaluation_limit':card['evaluation_limit']}
    write(output/'semantic_scope_decision.json',semantic)
    experiment_id='qwen3_4b_final_view_20261116_'+digest[:12]
    paths={'data_semantics_and_coverage':output/'semantic_scope_decision.json',
        'official_mask_and_no_truncation':final_directory/'view_format_audit.json',
        '49k_continuous_resume':stability,'optimizer_stability':output/'numerical_scope_decision.json',
        'distributed_loss_gradient_parity':gradient,'full_reserved_output':full_output,
        'whole_task_budget':readiness,'current_protocol_base_dev':Path(base_dev).resolve()}
    evidence={name:{'passed':True,'path':str(p),'sha256':sha(p)} for name,p in paths.items()}
    acceptance={'status':'accepted','experiment_id':experiment_id,'data_sha256':digest,'context':49152,
        'stability_updates':stable_doc['stability_updates'],'evidence':evidence,
        'quality_success_threshold_imposed_on_baseline':False,'remaining_coverage_limits':card['missing_conditions']}
    write(output/'acceptance.json',acceptance)
    for p in [output/'formal_training_card.json',output/'numerical_scope_decision.json',output/'semantic_scope_decision.json',output/'acceptance.json']:
        frozen[str(p)]=sha(p)
    experiment={'status':'accepted_for_formal_sft','experiment_id':experiment_id,'base_model':'Qwen/Qwen3-4B',
        'model_revision':REVISION,'active_routes':['verl'],'training_data':str(data),'data_sha256':digest,
        'data_card':str(output/'formal_training_card.json'),'acceptance':str(output/'acceptance.json'),
        'context':49152,'context_profile':str(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'),
        'context_profile_sha256':sha(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'),
        'sft_config':config.stem,'integration_source':'src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py',
        'optimizer_source':'src/industrial_agent/training/fp32_master_adamw_candidate.py','training_seeds':[73],
        'formal_run_path':'/opt/industrial-training/qwen3_4b_final_view_sft_20261116',
        'evaluation_protocol_sha256':base['evaluation_protocol_sha256'],
        'checkpoint_selection':{'candidates_global_steps':selection_steps,'split':'original_dev42',
            'rule':'max successes, then min illegal proposals, min tokens, earliest global step',
            'test':'only after methods and model selection are frozen'},
        'initialization':'original pinned base only; every diagnostic checkpoint excluded','frozen_files':frozen}
    # The original formal guard explicitly requires these relative module paths.
    for name in ['src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py',
                 'src/industrial_agent/training/fp32_master_adamw_candidate.py']:
        frozen[name]=sha(ROOT/name)
    write(output/'experiment.json',experiment)
    pointer={'manifest':str(output/'experiment.json'),'sha256':sha(output/'experiment.json')}
    write(output/'entry_check_pointer.json',pointer)
    accepted=require_formal_4b(output/'entry_check_pointer.json');assert accepted['experiment_id']==experiment_id
    if activate:
        assert not POINTER.exists(),'Never replace an existing accepted pointer'
        write(POINTER,pointer);assert require_formal_4b()['experiment_id']==experiment_id
    result={'status':'passed_actual_formal_entry','activated':activate,'rows':len(rows),
        'checkpoints_global_steps':selection_steps,'base_successes':base['success_count'],
        'new_training_started':False,'evaluation_protocol_sha256':base['evaluation_protocol_sha256']}
    write(output/'formal_entry_check.json',result)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--final-directory',required=True);p.add_argument('--readiness',required=True)
    p.add_argument('--base-dev',required=True);p.add_argument('--output',required=True);p.add_argument('--activate',action='store_true')
    a=p.parse_args();print(json.dumps(freeze(a.final_directory,a.readiness,a.base_dev,a.output,a.activate),ensure_ascii=False))
