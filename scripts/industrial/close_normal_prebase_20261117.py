"""Bind exact new files and technical checks; never authorizes SFT."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'))
from local_4b_identity import sha
BASE=ROOT/'artifacts/industrial/normal_primary_20261117';FINAL=BASE/'final_candidate'
def read(p):return json.loads(p.read_text())
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def main():
    card=read(FINAL/'data_card.json');registry=read(FINAL/'evidence_registry.json');old=ROOT/'artifacts/industrial/execution_20261116/final_candidate';prior=read(old/'exact_final_file_readiness.json')
    for p,h in registry['files'].items():assert sha(p)==h,p
    # Existing numerics and exact old-file checks keep their original applicability.
    for p,h in prior['files'].items():assert sha(p)==h,p
    assert read(BASE/'teacher3/summary.json')['status']=='completed_normal_teacher'
    same=sha(FINAL/'conservative_train_view.jsonl')==prior['training_view_sha256'] and sha(FINAL/'train.jsonl')==prior['archive_sha256']
    files=dict(registry['files']);files[str(old/'exact_final_file_readiness.json')]=sha(old/'exact_final_file_readiness.json')
    if same:
        checks={'mode':'byte-identical files; exact previous format/loader checks reused','prior_readiness_sha256':sha(old/'exact_final_file_readiness.json')}
    else:
        for key,name in [('canonical','train.jsonl'),('view','conservative_train_view.jsonl')]:
            path=FINAL/(key+'_format_audit.json');a=read(path)
            assert a['data_sha256']==sha(FINAL/name) and a['prompt_and_action_mask_verified'] and not a['truncation'] and a['output_reserve']==4096
            assert a['max_prompt_length']+4096<=49152;files[str(path)]=sha(path)
        path=FINAL/'view_loader_resume_verl/result.json';loader=read(path)
        assert loader['status']=='passed' and loader['data_sha256']==sha(FINAL/'conservative_train_view.jsonl') and loader['all_final_rows_seen_exactly_once'] and loader['new_process_resume_same_indices_tokens_and_masks']
        files[str(path)]=sha(path);checks={'mode':'new exact files checked','loader':loader,'archive_format':read(FINAL/'canonical_format_audit.json'),'view_format':read(FINAL/'view_format_audit.json')}
    # Full mapping and source index must cover the archive; retained rows cover the view.
    mapping=[json.loads(l) for l in (FINAL/'row_decisions.jsonl').read_text().splitlines()]
    index=[json.loads(l) for l in (FINAL/'evidence_index.jsonl').read_text().splitlines()]
    assert len(mapping)==len(index)==card['canonical']['rows']
    retained=[r for r in mapping if r['decision']=='retain'];assert len(retained)==card['offline_training_view']['rows']
    assert sorted(r['view_row_1based'] for r in retained)==list(range(1,len(retained)+1))
    for rel in ['teacher3/summary.json','teacher3/OPERATION_CLOSED.json','teacher3/post_batch_local_review/accounting.json','prompt_selection.json','prompt_semantic_review/semantic_summary.json','reachability_v5_guard_revision/summary.json','training_match_audit.json','guard_rejection_reproduction.json','guard_revision_exact_replay.json','guard_revision_tests.xml','expert_output_budget_diagnosis.json']:
        p=BASE/rel;files[str(p)]=sha(p)
    files[str(Path(__file__).resolve())]=sha(__file__)
    technical={'status':'passed','exact_file_checks':checks,'rows':len(retained),'training_view_sha256':sha(FINAL/'conservative_train_view.jsonl'),'archive_sha256':sha(FINAL/'train.jsonl'),'context':49152,'output_reserve':4096,'prior_numerics_reused_with_same_math_only':True,'prior_numerics_scope':prior['prior_numerics_scope'],'new_file_gradient_or_optimizer_run_claimed':False,'diagnostic_checkpoint_used_for_initialization':False,'formal_sft_accepted':False}
    write(FINAL/'exact_final_file_readiness.json',technical);files[str(FINAL/'exact_final_file_readiness.json')]=sha(FINAL/'exact_final_file_readiness.json')
    card['status']='frozen_exact_file_checks_passed_for_normal_baseline';card['exact_file_readiness']=str(FINAL/'exact_final_file_readiness.json');(FINAL/'data_card.json').write_text(json.dumps(card,ensure_ascii=False,indent=2)+'\n');files[str(FINAL/'data_card.json')]=sha(FINAL/'data_card.json')
    write(BASE/'normal_prebase_readiness.json',{'status':'ready_for_fixed_normal_base9','files':files,'exact_file_checks_passed':True,'normal_environment_checks':'13/13 reference runs, six negative mutations rejected; not model demonstrations','expert_generation_fixed':True,'model_weights_unchanged':True,'sft_started':False,'formal_sft_accepted':False,'stop_after_step':7,'limits':['One synthetic device; three training-shared mechanisms, nine instances.','Chinese inference prompt differs from historical English training prompts.','Primary success additionally requires independent knowledge-use review.','Old dev42 remains paused; no unseen-mechanism claim.']})
    print({'status':'ready_for_fixed_normal_base9','rows':len(retained),'same_bytes_as_prior':same,'sft_started':False})
if __name__=='__main__':main()
