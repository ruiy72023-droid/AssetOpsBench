"""Issue a bounded exact-file card, preserving explicit project-wide gaps."""
import argparse
from collections import Counter
import json
from pathlib import Path
from split_policy_gate_v2_20261114 import sha

ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
OP=B/'scope_v2_fee_waiver_20261114'


def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')


def close(candidate, loader):
    manifest=read(candidate/'manifest.json');digest=sha(candidate/'train.jsonl')
    coverage=read(candidate/'coverage_compatibility.json');official=read(candidate/'official_verl_audit.json')
    resume=read(loader/'result.json');scope=read(B/'scope_v2_inventory_plan_20261114/collection_plan.json')
    inventory=read(B/'scope_v2_inventory_plan_20261114/inventory.json')
    collection=read(OP/'teacher_once/report.json');admission=read(candidate/'source_admission.json')
    assert manifest['data_sha256']==coverage['data_sha256']==official['data_sha256']==digest
    assert official['rows']==manifest['training_rows'] and official['output_reserve']==4096
    assert official['prompt_and_action_mask_verified'] and official['only_action_eos_and_official_newline_supervised']
    assert not official['truncation'] and official['max_prompt_length']+4096<=49152
    assert resume['status']=='passed' and resume['all_final_rows_seen_exactly_once'] and resume['new_process_resume_same_indices_tokens_and_masks']
    assert read(loader/'plan.json')['data_sha256']==digest
    assert sha(candidate/'canonical_all.jsonl')==manifest['canonical_sha256']
    assert sha(candidate/'evidence_index.jsonl')==manifest['evidence_index_sha256']
    assert not coverage['group_leakage'] and coverage['dev_task_count']==coverage['test_task_count']==42
    baseline=ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    assert sha(baseline)=='d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'
    assert (candidate/'train.jsonl').read_bytes().startswith(baseline.read_bytes())
    files={}
    def register(p,expected=None):
        p=Path(p).resolve();h=sha(p);assert expected is None or h==expected,str(p);files[str(p)]=h
    for name,h in manifest['frozen_inputs'].items():register(name,h)
    prior_registry=B/'v21_revised_candidate_20261114/evidence_registry.json'
    for name,h in read(prior_registry)['files'].items():register(name,h)
    register(prior_registry)
    for name in ['manifest.json','source_admission.json','train.jsonl','canonical_all.jsonl','evidence_index.jsonl','deduplication_rows.jsonl','coverage_compatibility.json','official_verl_audit.json']:
        register(candidate/name)
    for name in ['plan.json','result.json','full_continuous.json','full_resume.json','odd_continuous.json','odd_resume.json']:register(loader/name)
    for name in ['fee_waiver.json','verification.json','egress_authorization.json','reuse_source_admission.json',
                 'teacher_once/report.json','teacher_settlement_audit.json','review_settlement_audit.json',
                 'unified17_protocol_scope.json','technical_reuse_scope.json','successful_export/failure.json',
                 'offline_checks.xml']:
        register(OP/name)
    for p in [ROOT/'scripts/industrial/export_scope_v2_rejected_safe_20261114.py',
              ROOT/'scripts/industrial/review_scope_v2_accounting_only_20261114.py',
              ROOT/'scripts/industrial/admit_scope_v2_reviewed_20261114.py',
              ROOT/'scripts/industrial/audit_scope_v2_coverage_20261114.py',
              ROOT/'tests/industrial/test_public_input_scope_v2_20261114.py',
              ROOT/'tests/industrial/test_operation_fee_waiver_20261114.py']:
        register(p)
    for name in ['collection_plan.json','inventory.json','inventory.md']:register(B/'scope_v2_inventory_plan_20261114'/name)
    register(B/'split_scope_review_v2_20261114/policy.json')
    register(B/'split_scope_review_v2_20261114/report.json')
    for path in admission['admission_files']:
        a=read(path);register(path)
        for name,h in a['frozen_files'].items():register(name,h)
    protocol=read(OP/'teacher_once/protocol.json');register(OP/'teacher_once/protocol.json')
    register(OP/'teacher_once/selection.json',protocol['selection_sha256'])
    for name,h in protocol['files'].items():register(OP/'teacher_once/source_bundle'/Path(name).relative_to(ROOT),h)
    for c in protocol['cases']:
        d=OP/'teacher_once'/c['directory'];register(d/'plan.json',c['plan_sha256'])
        for name in ['started.json','verdict.json','summary.json','checkpoint/manifest.json']:
            if (d/name).exists():register(d/name)
        if (d/'checkpoint/manifest.json').exists():
            for name,h in read(d/'checkpoint/manifest.json')['files'].items():register(d/'checkpoint'/name,h)
    for r in map(json.loads,(candidate/'evidence_index.jsonl').read_text().splitlines()):
        src=r['source'];register(src.get('resolved_trace') or src['source_trace'],src['source_trace_sha256'])
    demonstrated={e['task_id'] for e in manifest['episodes']}|{'short_train_20'}
    outcomes={r['task_id']:r for r in collection['results']}
    all60=[]
    for r in inventory['records']:
        tid=r['task_id'];v=outcomes.get(tid)
        if tid in demonstrated:disposition='admitted_complete_demonstration'
        elif v and not v['score']['success']:disposition='hard_failure_excluded_gap'
        elif v:disposition='hard_pass_semantic_not_admitted_gap'
        else:disposition=r['disposition']
        all60.append({**r,'final_disposition':disposition,'condition_has_admitted_episode':tid in demonstrated})
    totals={'fixtures':60,'eligible':54,'quarantined':6,'admitted_conditions':len(demonstrated),
            'missing_eligible_conditions':len(coverage['missing_conditions']),
            'all60_dispositions':dict(Counter(r['final_disposition'] for r in all60))}
    write(candidate/'all60_final_disposition.json',{'status':'explicit_final_scope','counts':totals,'records':all60})
    register(candidate/'all60_final_disposition.json')
    history17=ROOT/'artifacts/industrial/common_budget_calibration_v12_20261113/capacity_report.json'
    historical=read(history17);register(history17)
    limits=['Original1190 preserved without activating938 sampling; historical review coverage retains original limits.',
            'Fixture counts are not independent mechanism counts; uncollected conditions and excluded failures remain explicit gaps.',
            'Original dev42/test42 task instances stay out of training, but source definitions were inspected and shared components are trained; no unseen-component generalization claim.',
            'Reused34-decision episode has raw independent33 acceptable/1error; source accepts one confirmed bounded readonly redundant query as an efficiency defect. Raw labels and unchanged source remain.',
            'Prior5-decision episode retains its independent3acceptable/2error and original typed-record source adjudications; no blanket independent acceptance claim.',
            'Current fee waiver removes project financial blocking only; actual usage and historical charges remain recorded. Not a claim that API usage is free.',
            'Unified17 suite lacks same-current-protocol full measurement; historicalV12 completed3/17 and remains not accepted. No automatic17 rerun.',
            'Prior4B numeric/resume evidence is reused only within recorded training-math scope; no new model training/evaluation computation or overall final4B readiness claim.',
            'No dev42 base evaluation, test or SFT activation.']
    write(candidate/'scope_acceptance.json',{'status':'accepted_bounded_data_increment_with_explicit_gaps',
          'data_sha256':digest,'criteria_plan':str(B/'scope_v2_inventory_plan_20261114/collection_plan.json'),
          'fixed_selected':scope['task_ids'],'measured_cases':collection['completed_cases'],
          'collection_stop':collection['stop'],'all_selected_quality_success_required':False,
          'source_review_complete':True,'whole_episode_admission':True,'exact_file_audits_passed':True,
          'coverage':totals,'overall_mechanism_coverage_accepted':False,'unified17_accepted':False,
          'historical17_completed':historical['completed_cases'],'final4b_overall_accepted':False,
          'limitations':limits,'accepted_for_sft':False})
    register(candidate/'scope_acceptance.json');register(Path(__file__).resolve())
    write(candidate/'evidence_registry.json',{'status':'verified','data_sha256':digest,'files':files,
          'original_inputs_outputs_and_raw_scores_modified':False,'excluded_failures_retained':True})
    new_total=manifest['training_rows']-1190
    card={'status':'accepted_bounded_scope_v2_data_increment_overall_gaps_disclosed',
          'data_sha256':digest,'decisions':manifest['training_rows'],'historical_decisions':1190,
          'new_decisions_total':new_total,'added_since1195':manifest['new_rows'],
          'demonstrated_expansion_conditions':sorted(demonstrated),'missing_conditions':coverage['missing_conditions'],
          'split_policy':'20261114_scope_v2','sampling':'none','original1190_prefix_preserved':True,
          'v6_episodes_included':False,'format_audit_passed':True,'loader_resume_audit_passed':True,
          'fee_guard':'disabled_current_operation; accounting retained','coverage':totals,
          'overall_mechanism_coverage_accepted':False,'unified17_accepted':False,'final4b_overall_accepted':False,
          'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,
          'formal_pointer_changed':False,'limitations':limits,'evidence_registry_sha256':sha(candidate/'evidence_registry.json')}
    write(candidate/'data_card.json',card)
    print(json.dumps({k:card[k] for k in ['status','decisions','added_since1195','data_sha256','demonstrated_expansion_conditions']}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--candidate',type=Path,required=True);p.add_argument('--loader',type=Path,required=True)
    a=p.parse_args();close(a.candidate.resolve(),a.loader.resolve())
