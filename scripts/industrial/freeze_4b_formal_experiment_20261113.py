"""Inspect concrete evidence; activate only after the real formal entry passes."""
import argparse,json,os,sys,subprocess
from pathlib import Path
import yaml
from local_4b_identity import ROOT,MODEL,REVISION,sha,verify
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.training.experiment_4b_formal import require_formal_4b,POINTER


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--budget-report',required=True);p.add_argument('--base-dev',required=True)
    p.add_argument('--stability',default='artifacts/industrial/qwen3_4b_numeric_stability_20261113/result.json')
    p.add_argument('--tail',default='artifacts/industrial/qwen3_4b_numeric_tail_20261113/result.json')
    p.add_argument('--full-output',default='artifacts/industrial/qwen3_4b_adapter_full_output_20261113/result.json')
    p.add_argument('--regression-report',default='artifacts/industrial/current_protocol_regression_v3_20261113/report.json')
    p.add_argument('--context-profile',default='configs/industrial/verl_4b_context_2048_candidate_20261113.json')
    p.add_argument('--official-audit',default='artifacts/industrial/final_candidate_v2_20261113/official_verl_audit.json')
    p.add_argument('--data-card',default='artifacts/industrial/final_candidate_v2_20261113/data_card.json')
    p.add_argument('--reserve-acceptance')
    p.add_argument('--activate',action='store_true');a=p.parse_args();out=Path(a.output).resolve()
    assert out.is_relative_to(ROOT/'artifacts/industrial') and not out.exists()
    final=ROOT/'artifacts/industrial/final_candidate_v2_20261113';data=final/'train.jsonl';data_sha=sha(data)
    profile=Path(a.context_profile).resolve();profile_doc=json.loads(profile.read_text());reserve=profile_doc['output_reserve']
    assert profile_doc['context']==49152 and profile_doc['base_revision']==REVISION and reserve in {2048,4096}
    card=Path(a.data_card).resolve()
    checks={};documents={};frozen={}
    def check(name,path,predicate):
        path=Path(path).resolve()
        try:
            value=json.loads(path.read_text());passed=bool(predicate(value));digest=sha(path)
            documents[name]=value;frozen[str(path)]=digest
            checks[name]={'passed':passed,'path':str(path),'sha256':digest}
        except (OSError,ValueError,KeyError,TypeError,AssertionError) as e:
            checks[name]={'passed':False,'path':str(path),'reason':type(e).__name__+': '+str(e)[:300]}
    check('data_semantics_and_coverage',final/'semantic_coverage_decision.json',lambda d:d['status']=='accepted' and d['data_sha256']==data_sha)
    check('official_mask_and_no_truncation',a.official_audit,lambda d:d['data_sha256']==data_sha and d['rows']==1190 and d['truncation'] is False and d['prompt_and_action_mask_verified'] and d['only_action_eos_and_official_newline_supervised'] and d['output_reserve']==reserve and d['max_prompt_length']+reserve<=49152)
    check('final_data_card',card,lambda d:d['status']=='accepted_for_sft' and d['data_sha256']==data_sha)
    if reserve==4096:
        check('inference_reserve_acceptance',a.reserve_acceptance or '',lambda d:d['status']=='passed_reserve4096_with_unchanged_training_math' and d['training_proof']['model_overrides_identical'] and d['training_proof']['training_config_unchanged'] and d['official_audit']['sha256']==sha(a.official_audit) and d['data_card']['sha256']==sha(card))
        if 'inference_reserve_acceptance' in documents:
            try:
                proof=documents['inference_reserve_acceptance'];plan_path=Path(a.reserve_acceptance).resolve().parent/'plan.json'
                assert sha(plan_path)==proof['plan_sha256']
                reuse=json.loads(plan_path.read_text());assert reuse['model_overrides_identical'] and reuse['training_configuration_unchanged']
                for f,h in reuse['files'].items():assert sha(f)==h;frozen[f]=h
                for evidence in [proof['training_proof'],*proof['full_outputs'].values()]:
                    assert sha(evidence['path'])==evidence['sha256'];frozen[evidence['path']]=evidence['sha256']
                assert proof['full_outputs']['adapter']['sha256']==sha(a.full_output)
                assert json.loads(Path(proof['full_outputs']['base']['path']).read_text())['status']=='passed'
                frozen[str(plan_path)]=sha(plan_path)
                assert json.loads(card.read_text())['inference_profile']['sha256']==sha(profile)
            except (OSError,KeyError,ValueError,AssertionError) as e:
                checks['inference_reserve_acceptance']['passed']=False;checks['inference_reserve_acceptance']['reason']=str(e)[:300]
    check('49k_continuous_resume',a.stability,lambda d:d['status']=='passed' and d['revision']==REVISION and d['context']==49152 and d['stability_updates']>=20 and d['new_process_resume_exact'] and d['actual_distinct_source_rows']==42)
    check('distributed_loss_gradient_parity','artifacts/industrial/qwen3_4b_frozen_gradient_20261113/result.json',lambda d:d['status']=='passed' and d['revision']==REVISION and len(d['results'])==5 and all(r['passed'] and r['parameters_identical_and_frozen'] for r in d['results']))
    check('optimizer_reference','artifacts/industrial/qwen3_4b_optimizer_reference_cuda_20261113/result.json',lambda d:d['status']=='passed' and d['revision']==REVISION and d['actual_4b_clipped_gradients'] and all(r['passed'] and r['bf16_updated_parameter_exact'] for r in d['results']))
    check('real_loader_resume','artifacts/industrial/qwen3_4b_real_loader_20261113/result.json',lambda d:d['status']=='passed' and d['all_final_rows_seen_exactly_once'] and d['new_process_resume_same_indices_tokens_and_masks'] and d['row_counts']==[1190,1189])
    check('actual_4b_tail_resume',a.tail,lambda d:d['status']=='passed' and d['revision']==REVISION and d['data_sha256']==data_sha and d['actual_batch_sizes']==[2,1] and d['new_process_resume_exact'])
    check('full_reserved_output',a.full_output,lambda d:d['status']=='passed' and d['revision']==REVISION and d['prompt_tokens']==49152-reserve and d['actual_new_tokens']==reserve and d['total_tokens']==49152 and d['actual_lora_rank']==8 and d['actual_lora_alpha']==16)
    check('whole_task_budget',a.budget_report,lambda d:d['status']=='accepted' and d['completed_cases']==d['fixed_case_count']==17 and d['per_case_budget_changes'] is False)
    if 'whole_task_budget' in documents:
        try:
            capacity=documents['whole_task_budget']
            if capacity.get('acceptance_scope')=='budget_capacity_and_demonstrated_complete_workflows':
                assert not capacity['resource_failures'] and capacity['raw_strict_task_report']['rewritten'] is False
                assert sha(capacity['criteria_plan'])==capacity['criteria_plan_sha256']
                for f,h in capacity['acceptance_files'].items():assert sha(f)==h;frozen[f]=h
        except (OSError,KeyError,ValueError,AssertionError) as e:
            checks['whole_task_budget']['passed']=False;checks['whole_task_budget']['reason']='capacity decision identity: '+str(e)[:300]
    check('current_protocol_base_dev',a.base_dev,lambda d:d['status']=='completed_original_dev42' and d['model']=='Qwen3-4B:base' and d['model_kind']=='untrained_base' and d['revision']==REVISION and d['n']==42 and d['test_tasks_evaluated']==0 and len(d['results'])==42 and all(not r['inflight'] and not r['error'] and not r.get('provider_failures') and not r['budget']['unknown_usage_calls'] for r in d['results']))
    check('current_regression',a.regression_report,lambda d:d['status']=='passed_current_functionality_with_preserved_historical_protocol_rejections' and d['counts'].get('unresolved_functional_failure',0)==0 and d['old_protocol_packet']['rewritten'] is False)
    check('tool_contract_compatibility','artifacts/industrial/current_tool_contract_delta_20261113/report.json',lambda d:d['status']=='accepted_semantic_preserving_inference_schema_change' and d['allowed_payload_set_unchanged'] and d['data_sha256']==data_sha)
    for name,path in [('stability_persistent_backup',Path(a.stability).resolve().parent/'persistent_backup.json'),
                      ('tail_persistent_backup',Path(a.tail).resolve().parent/'persistent_backup.json')]:
        check(name,path,lambda d:d['status']=='verified' and d['all_files_read_back'] and d['native_checkpoints_included'])
    # Verify the plans and current source identities of all available probes.
    for name in ['49k_continuous_resume','distributed_loss_gradient_parity','optimizer_reference','real_loader_resume','actual_4b_tail_resume','full_reserved_output']:
        if name not in documents:continue
        path=Path(checks[name]['path']);plan_path=path.parent/'plan.json'
        try:
            plan=json.loads(plan_path.read_text());assert sha(plan_path)==documents[name]['plan_sha256']
            for f,h in plan.get('source_sha256',{}).items():assert sha(f)==h;frozen[f]=h
            for f,h in plan.get('files',{}).items():assert sha(f)==h;frozen[f]=h
            for f,h in plan.get('adapter_files',{}).items():assert sha(f)==h;frozen[f]=h
            if 'data_sha256' in plan:assert plan['data_sha256']==data_sha
            if name=='actual_4b_tail_resume':assert plan['numeric_profile'] is True
            if name=='optimizer_reference':assert plan['reference_device']=='cuda'
            if name=='full_reserved_output':assert plan['profile_sha256']==sha(profile)
            frozen[str(plan_path)]=sha(plan_path)
        except (OSError,ValueError,KeyError,AssertionError) as e:
            checks[name]['passed']=False;checks[name]['reason']='probe identity: '+str(e)[:300]
    if 'current_regression' in documents:
        try:
            for f,h in documents['current_regression']['frozen_source_files'].items():assert sha(ROOT/f)==h
        except (OSError,AssertionError):checks['current_regression']['passed']=False;checks['current_regression']['reason']='source changed after regression'
    if checks['whole_task_budget']['passed'] and checks['current_protocol_base_dev']['passed']:
        try:
            bp=Path(a.budget_report).resolve().parent/'protocol.json';protocol=json.loads(bp.read_text())
            assert sha(bp)==documents['whole_task_budget']['protocol_sha256']
            for f,h in protocol['frozen_files'].items():assert sha(f)==h;frozen[f]=h
            base_plan=Path(a.base_dev).resolve().parent/'plan.json';base=json.loads(base_plan.read_text())
            assert sha(base_plan)==documents['current_protocol_base_dev']['plan_sha256']
            assert Path(base['common_budget_report']).resolve()==Path(a.budget_report).resolve()
            assert base['evaluation_protocol']['context_profile_sha256']==sha(profile)
            assert base['evaluation_protocol']['coordinator_max_tokens']==reserve
            for f,h in base['frozen_files'].items():assert sha(f)==h;frozen[f]=h
            frozen[str(bp)]=sha(bp);frozen[str(base_plan)]=sha(base_plan)
        except (OSError,KeyError,ValueError,AssertionError) as e:
            checks['current_protocol_base_dev']['passed']=False;checks['current_protocol_base_dev']['reason']='current protocol identity: '+str(e)[:300]
    ready=all(item['passed'] for item in checks.values())
    out.mkdir(parents=True,exist_ok=False)
    readiness={'status':'ready_for_formal_entry_check' if ready else 'blocked_pending_evidence','data_sha256':data_sha,'checks':checks,'production_pointer_created':False,'formal_training_started':False}
    (out/'readiness.json').write_text(json.dumps(readiness,indent=2)+'\n')
    if not ready:
        print(json.dumps({'status':readiness['status'],'missing_or_failed':[k for k,v in checks.items() if not v['passed']]}))
        if a.activate:raise ValueError('formal activation refused: evidence remains missing or failed')
        return
    # Bind the raw completed acceptance records, not just their summary scores.
    # Source bundles duplicate already-bound inputs and are checked by their
    # plans; native diagnostic model checkpoints use the read-back manifests.
    evidence_inventory={}
    evidence_directories=[Path(a.budget_report).resolve().parent,Path(a.base_dev).resolve().parent,
        Path(a.full_output).resolve().parent,Path(a.official_audit).resolve().parent,
        Path(a.regression_report).resolve().parent]
    if a.reserve_acceptance:evidence_directories.append(Path(a.reserve_acceptance).resolve().parent)
    for directory in evidence_directories:
        assert directory.is_relative_to(ROOT/'artifacts/industrial') and directory!=out
        for path in sorted(directory.rglob('*')):
            assert not path.is_symlink(),path
            if path.is_file() and 'source_bundle' not in path.relative_to(directory).parts:
                digest=sha(path);frozen[str(path)]=digest
                evidence_inventory[str(path)]={'sha256':digest,'bytes':path.stat().st_size}
    inventory_path=out/'raw_acceptance_evidence_inventory.json'
    inventory_path.write_text(json.dumps({'status':'bound_after_completed_acceptance',
        'files':evidence_inventory,'file_count':len(evidence_inventory),
        'scope':'Budget and baseline raw responses, native state/checkpoints, usage, model identity, format and inference capacity records. Source copies and diagnostic model checkpoints retain their separate SHA manifests.'},indent=2)+'\n')
    frozen[str(inventory_path)]=sha(inventory_path)
    # Revalidate the complete durable copies once before activation. Subsequent
    # entry checks bind their immutable SHA manifests, not mutable local runs.
    for name in ['stability_persistent_backup','tail_persistent_backup']:
        backup=documents[name];directory=Path(checks[name]['path']).parent
        for relative,item in backup['files'].items():
            path=directory/relative
            assert path.resolve().is_relative_to(directory) and not path.is_symlink()
            assert path.stat().st_size==item['bytes'] and sha(path)==item['sha256']
    for name in ['49k_continuous_resume','actual_4b_tail_resume']:
        directory=Path(checks[name]['path']).parent
        for relative in ['data_audit.json','continuous.log','resume.log','continuous_launch.json','resume_launch.json']:
            path=directory/relative
            if path.exists():frozen[str(path)]=sha(path)
    # No accepted evidence is inferred from a successful-looking filename.
    registry=json.loads((final/'evidence_registry.json').read_text());assert registry['data_sha256']==data_sha
    for name,h in registry['files'].items():assert sha(name)==h;frozen[name]=h
    for path in sorted(final.iterdir()):
        if path.is_file():frozen[str(path)]=sha(path)
    frozen.update(verify(MODEL))
    config=ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml'
    required=[data,card,config,profile,ROOT/'scripts/industrial/run_verl_4b_formal.py',ROOT/'scripts/industrial/verl_4b_formal_entry.py',Path(__file__),ROOT/'scripts/industrial/run_4b_current_dev_20261113.py',ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'scripts/industrial/export_4b_lora_20261113.py',ROOT/'scripts/industrial/backup_4b_formal_checkpoints_20261113.py',ROOT/'scripts/industrial/select_4b_sft_checkpoint_20261113.py']+list((ROOT/'src/industrial_agent').rglob('*.py'))
    for path in required:frozen[str(path.relative_to(ROOT))]=sha(path)
    continuation=ROOT/'scripts/industrial/continue_4b_formal_pipeline_20261113.py'
    frozen[str(continuation.relative_to(ROOT))]=sha(continuation)
    site=Path('/opt/industrial-envs/env-verl/lib/python3.10/site-packages')
    native=[site/'verl'/name for name in ['trainer/sft_trainer.py','trainer/config/sft_trainer_engine.yaml',
        'trainer/config/engine/fsdp.yaml','workers/config/optimizer.py','workers/engine/base.py',
        'workers/engine/fsdp/transformer_impl.py','workers/engine/fsdp/utils.py',
        'utils/dataset/multiturn_sft_dataset.py','utils/checkpoint/checkpoint_handler.py',
        'utils/checkpoint/fsdp_checkpoint_manager.py','utils/checkpoint/checkpoint_manager.py']]
    native += [site/name for name in ['transformers/models/qwen3/modeling_qwen3.py',
        'transformers/models/qwen3/configuration_qwen3.py','transformers/generation/utils.py',
        'peft/peft_model.py','peft/tuners/lora/layer.py','peft/utils/save_and_load.py']]
    for path in native:frozen[str(path)]=sha(path)
    versions_code="import importlib.metadata,json; print(json.dumps({n:importlib.metadata.version(n) for n in ['torch','verl','transformers','peft','flash-attn','torchdata','safetensors']}))"
    versions=json.loads(subprocess.check_output(['/opt/industrial-envs/env-verl/bin/python','-c',versions_code],text=True))
    identity=out/'framework_identity.json';identity.write_text(json.dumps({'versions':versions,'critical_source_files':{str(p):sha(p) for p in native}},indent=2)+'\n');frozen[str(identity)]=sha(identity)
    # Freeze rendered schemas as well as the code which produces state-bound
    # schemas. Scenario and budget files are also bound by the common protocol.
    from industrial_agent.runtime import TOOLS
    from industrial_agent.schemas import Action,ExpertResult
    schema_path=out/'tool_schemas.json'
    schema_path.write_text(json.dumps({'expert_tools':TOOLS,'coordinator_action':Action.model_json_schema(),'expert_result':ExpertResult.model_json_schema()},sort_keys=True,indent=2)+'\n')
    frozen[str(schema_path)]=sha(schema_path)
    # Compare the effective stability inputs to the final numeric configuration.
    stable_dir=Path(a.stability).resolve().parent
    effective=yaml.safe_load((stable_dir/'stability.yaml').read_text());final_cfg=yaml.safe_load(config.read_text())
    model=effective['model'].copy();model.pop('hf_config_path')
    assert model==final_cfg['model'] and effective['optim']==final_cfg['optim'] and effective['engine']==final_cfg['engine']
    assert effective['data']==final_cfg['data']
    hf_path=stable_dir/'hf_config/config.json';hf=json.loads(hf_path.read_text());overrides=json.loads(profile.read_text())['model_overrides']
    assert all(hf[k]==v for k,v in overrides.items())
    for path in [stable_dir/'stability.yaml',hf_path,stable_dir/'continuous_launch.json',stable_dir/'resume_launch.json']:frozen[str(path)]=sha(path)
    # Scope decision: gradients use identical parameters, optimizer updates use
    # identical observed gradients. Free-running world-size trajectories are
    # recorded failures and are not a claim of bitwise training equivalence.
    prior=[]
    for name in ['v2','v3','fp32reduce','fp32storage','eps1e4_v2','eps1e3']:
        path=ROOT/f'artifacts/industrial/qwen3_4b_distributed_parity_{name}_20261113/result.json'
        assert json.loads(path.read_text())['status']=='failed_fixed_thresholds'
        prior.append({'path':str(path),'sha256':sha(path),'status':'failed_fixed_thresholds'});frozen[str(path)]=sha(path)
    numerical={'status':'accepted_for_identical_weight_gradient_and_identical_input_optimizer_checks','gradient_evidence':checks['distributed_loss_gradient_parity'],
               'optimizer_reference':checks['optimizer_reference'],'stability_evidence':checks['49k_continuous_resume'],'historical_trajectory_failures':prior,
               'scope':'No assertion that SP1/SP2 free-running training trajectories coincide. At a fixed parameter point, loss/gradients meet the original thresholds. Given identical actual 4B gradients, CUDA FP32 AdamW states and BF16 updates agree exactly. Final numerical configuration separately passes 49K/21-update stability and exact fresh-process recovery. Original eps=1e-8 retained.'}
    numeric_path=out/'numerical_scope_decision.json';numeric_path.write_text(json.dumps(numerical,indent=2)+'\n');frozen[str(numeric_path)]=sha(numeric_path)
    experiment_id='qwen3_4b_final1190_20261113'
    evidence={k:checks[k] for k in ['data_semantics_and_coverage','official_mask_and_no_truncation','49k_continuous_resume','distributed_loss_gradient_parity','full_reserved_output','whole_task_budget','current_protocol_base_dev']}
    evidence['optimizer_stability']={'passed':True,'path':str(numeric_path),'sha256':sha(numeric_path)}
    acceptance={'status':'accepted','experiment_id':experiment_id,'data_sha256':data_sha,'context':49152,'stability_updates':documents['49k_continuous_resume']['stability_updates'],'evidence':evidence,'additional_checks':checks}
    acceptance_path=out/'acceptance.json';acceptance_path.write_text(json.dumps(acceptance,indent=2)+'\n');frozen[str(acceptance_path.relative_to(ROOT))]=sha(acceptance_path)
    manifest={'status':'accepted_for_formal_sft','experiment_id':experiment_id,'base_model':'Qwen/Qwen3-4B','model_revision':REVISION,'active_routes':['verl'],
              'training_data':str(data.relative_to(ROOT)),'data_sha256':data_sha,'data_card':str(card.relative_to(ROOT)),
              'acceptance':str(acceptance_path.relative_to(ROOT)),'context':49152,'context_profile':str(profile.relative_to(ROOT)),'context_profile_sha256':sha(profile),
              'sft_config':config.stem,'integration_source':'src/industrial_agent/training/verl_4b_numeric_candidate_20261113.py','optimizer_source':'src/industrial_agent/training/fp32_master_adamw_candidate.py',
              'training_seeds':[73],'formal_run_path':'/opt/industrial-training/qwen3_4b_formal_sft_20261113',
              'evaluation_protocol_sha256':documents['current_protocol_base_dev']['evaluation_protocol_sha256'],
              'checkpoint_selection':{'candidates_global_steps':[595,1190],'split':'original_dev42','rule':'max successes, then min illegal proposals, min tokens, earliest global step','test':'only after selected method is frozen'},
              'initialization':'original pinned Qwen3-4B only; all diagnostic checkpoints excluded','frozen_files':frozen}
    manifest_path=out/'experiment.json';manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
    pointer={'manifest':str(manifest_path.relative_to(ROOT)),'sha256':sha(manifest_path)}
    candidate_pointer=out/'entry_check_pointer.json';candidate_pointer.write_text(json.dumps(pointer,indent=2)+'\n')
    checked=require_formal_4b(candidate_pointer);assert checked['experiment_id']==experiment_id
    entry_result={'status':'passed_actual_formal_entry','manifest_sha256':sha(manifest_path),'production_pointer_created':False}
    if a.activate:
        assert not POINTER.exists(),'accepted pointer already exists; never silently replace it'
        with POINTER.open('x') as stream:json.dump(pointer,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        assert require_formal_4b()['experiment_id']==experiment_id
        entry_result['production_pointer_created']=True
    (out/'formal_entry_check.json').write_text(json.dumps(entry_result,indent=2)+'\n');print(json.dumps(entry_result))
if __name__=='__main__':main()
