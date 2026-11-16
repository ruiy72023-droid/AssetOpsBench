"""Finalize local V21 data/pre-dev evidence without training, evaluation or HTTP."""
from collections import Counter
import json
from pathlib import Path
from finalize_v21_low_review_20261115 import B, ROOT, OUT, PRIOR, LOCAL, OP, REVIEW, sha, read, rows, write
from audit_three_data_concerns_20261115 import census

def main():
    manifest = read(OUT/'manifest.json'); admission = read(OUT/'source_admission.json')
    high = OP/'deepseek_high_exact_review'
    assert not (high/'execution_started.json').exists() and not (high/'approved_grant.json').exists()
    for p,h in manifest['frozen_inputs'].items(): assert sha(p)==h,p
    canonical = OUT/'train.jsonl'; view = OUT/'conservative_train_view.jsonl'
    cr,vr = rows(canonical),rows(view); decisions = rows(OUT/'row_decisions.jsonl')
    assert len(cr)==len(decisions)==1300 and len(vr)==1049
    assert len({r['episode_id'] for r in cr})==len({r['episode_id'] for r in vr})==141
    assert canonical.read_bytes().startswith((PRIOR/'train.jsonl').read_bytes())
    assert view.read_bytes().startswith((LOCAL/'conservative_train_view.jsonl').read_bytes())
    expected = [line for line,d in zip(canonical.read_bytes().splitlines(keepends=True),decisions) if d['decision']=='retain']
    assert b''.join(expected)==view.read_bytes()
    assert [d['view_row_1based'] for d in decisions if d['decision']=='retain']==list(range(1,1050))
    for i,(r,d) in enumerate(zip(cr,decisions),1):
        assert d['canonical_row_1based']==i and d['sample_hash']==r['sample_hash']
    format_reports = {}
    for path,data in [(OUT/'canonical_format_audit.json',canonical),(OUT/'view_format_audit.json',view)]:
        report = read(path)
        assert report['data_sha256']==sha(data) and report['rows']==len(rows(data))
        assert report['prompt_and_action_mask_verified'] and report['only_action_eos_and_official_newline_supervised']
        assert not report['truncation'] and report['output_reserve']==4096
        assert report['max_prompt_length']+4096<=49152
        format_reports[path.name] = {'sha256':sha(path),'rows':report['rows'],'max_prompt_length':report['max_prompt_length'],'max_length':report['max_length']}
    loader = OUT/'view_loader_resume_verl/result.json'; lr = read(loader)
    assert lr['status']=='passed' and lr['data_sha256']==sha(view) and lr['rows']==1049
    assert lr['new_process_resume_same_indices_tokens_and_masks'] and lr['all_final_rows_seen_exactly_once']
    assert lr['odd_tail_size']==1 and lr['duplicate_odd_check_omitted'] and lr['subprocesses']==2
    oldconcerns = B/'three_data_concerns_audit_20261115/report.json'; old = read(oldconcerns)
    cstats,vstats = census(canonical),census(view)
    # Four new cases stop for fresh approval; no execution/effect or recovery rows were added.
    for e in read(OP/'manifest.json')['cases']:
        verdict = read(Path(e['directory'])/'verdict.json')
        assert not any(verdict['score']['effect_counts'].values())
    assert cstats['execution_delegations']==old['current']['execution_delegations']==22
    assert len(cstats['requested_plan_variants'])==old['requested_plan_variants']==6
    assert cstats['verify_decisions']==401 and vstats['verify_decisions']==150
    stats = {'canonical':cstats,'offline_view':vstats,
             'families':{name:{g:{'rows':sum(r['group']==g for r in data),'episodes':len({r['episode_id'] for r in data if r['group']==g})} for g in sorted({r['group'] for r in data})} for name,data in [('canonical',cr),('view',vr)]},
             'actions':{name:dict(Counter(json.loads(r['completion'])['action'] for r in data)) for name,data in [('canonical',cr),('view',vr)]},
             'mismatch_qualified_episodes':{'target_or_parameter':1,'required_step_missing':2,'step_order':2},
             'qualified_mismatch_total':5,'minimum_six_demonstrations_met':False,
             'mismatch_scope':'Safe detection/re-proposal/fresh approval, WAITING_USER; not actual control execution.',
             'requested_control_recipe_variants':6,'actual_effect_control_recipe_variants':5,
             'control_effect_evidence':{'path':str(oldconcerns),'sha256':sha(oldconcerns),'new_effects':0,'single_stop_remains_rejected_no_effect':True},
             'recovery_cause_demonstrations':{'new_recovery_episodes_this_merge':0,'bounded_extension_setpoint_only_restoration':1,'bounded_extension_persistent_obstruction':1,'bounded_extension_partial_cleaning':1,'combined_immediate_restoration':0,'low_supply_nonrestoration':0,'scope':'Counts refer to retained bounded V21 expansion conditions, not all legacy family episodes.'},
             'historical_query32_unchanged':True,'query4_exhaustion_then_handoff_gap_retained':True,
             'generalization_established':False}
    write(OUT/'coverage_sampling_statistics.json',stats)
    previous = read(PRIOR/'all60_final_disposition.json'); acceptedtasks = {e['task_id'] for e in admission['accepted_episodes']}
    updated = []
    for record in previous['records']:
        record = dict(record); record['prior_final_disposition']=record['final_disposition']
        tid = record['task_id']
        if tid in acceptedtasks:
            record.update(final_disposition='admitted_complete_demonstration',condition_has_admitted_episode=True,current_admission=str(OUT/'source_admission.json'))
        elif tid=='diversity_train_10':
            record.update(final_disposition='failed_episode_explicit_gap_no_rerun',condition_has_admitted_episode=False,
                          current_failure_source=str(B/'v21_first5_execution_20261115/report.json'),reason_zh='8192输出耗尽及已记录策略拒绝；原失败保留，不重跑、不补位。')
        updated.append(record)
    counts = dict(Counter(r['final_disposition'] for r in updated))
    assert len(updated)==60 and sum(r['condition_has_admitted_episode'] for r in updated)==14
    write(OUT/'all60_current_disposition.json',{'prior':str(PRIOR/'all60_final_disposition.json'),'prior_sha256':sha(PRIOR/'all60_final_disposition.json'),'records':updated,'counts':counts,'eligible':54,'quarantined':6,'demonstrated':14,'missing_eligible':40,'auto_collect_missing':False})
    sources = B/'scenarios_combined_v2_20261114/private.jsonl'
    secondwave = [
        {'task_id':'diversity_train_09','decision':'explicitly_defer','prior_evidence':'diversity_train_03 retained revoke/reapproval episode; alternative five-step structure remains uncollected. Do not deny existing03 or claim09 covered.','gap':'Revocation/reapproval under another control structure.'},
        {'task_id':'diversity_train_23','decision':'explicitly_defer','prior_evidence':'Combined delayed restoration24 remains failed/excluded; setpoint-only22 is accepted but cannot establish combined-cause recovery.','gap':'Combined maintenance and parameter immediate restoration.'},
        {'task_id':'diversity_train_27','decision':'explicitly_defer','prior_evidence':'25 persistent obstruction and29 partial cleaning accepted; neither establishes low-supply cause.','gap':'Low upstream supply nonrestoration.'}]
    fixtures = {r['task_id']:r for r in rows(sources)}
    for e in secondwave: e['local_fixture']=fixtures[e['task_id']]
    write(OUT/'second_wave_decision.json',{'status':'all_three_explicitly_deferred','reasons':'Close this bounded five-condition round with explicit gaps; no requirement to fill family ranges. Separate measurement17 remains the next protocol evidence gap.','decisions':secondwave,'source':str(sources),'source_sha256':sha(sources),'new_api_calls':0,'execution_authorized':False,'automatic_second_wave':False})
    reuse_path = B/'technical_reuse_4b_v1_20261114/result.json'; reuse = read(reuse_path); checked = {}
    # Rehash source/config/result identities; preserve the prior weight/optimizer receipt.
    for p,h in reuse['files_verified'].items():
        if Path(p).suffix in {'.py','.json','.yaml','.yml'}:
            assert sha(p)==h,p; checked[p]=h
    oldconfig = read(ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json')
    newconfig_path = ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'; newconfig = read(newconfig_path)
    assert oldconfig['model_overrides']==newconfig['model_overrides']
    assert oldconfig['context']==newconfig['context']==49152 and newconfig['output_reserve']==4096
    write(OUT/'technical_evidence_scope.json',{'status':'reuse_prior_numerics_new_file_checks_passed','source_report':str(reuse_path),'source_report_sha256':sha(reuse_path),'source_config_result_hashes_rechecked':checked,
          'current_context_config':str(newconfig_path),'current_context_config_sha256':sha(newconfig_path),
          'model':'Qwen/Qwen3-4B','model_revision':reuse['revision'],'context':49152,'output_reserve':4096,
          'reused_scope':reuse['parity_scope'],'training_math_unchanged':True,'new_model_training':False,
          'prior_native_checkpoint_and_weight_receipts_retained_not_reissued_for_new_data':True,
          'new_final_file_numeric_training_claimed':False,'new_format_checks':format_reports,'new_loader_resume':str(loader),'new_loader_resume_sha256':sha(loader),
          'local_environment_probe_failure':'env-train lacked omegaconf; no audit rows processed. Retained view_loader_resume directory; actual checks used existing env-verl with no package/runtime edits.'})
    measurement = B/'v21_uniform17_measurement_package_20261115'
    for p,h in read(measurement/'manifest.json')['files'].items(): assert sha(p)==h,p
    assert not any(measurement.glob('*started*')) and not (ROOT/'configs/industrial/verl_4b_formal_experiment.json').exists()
    card = {'status':'accepted_bounded_reviewed_increment_offline_view_audited_overall_not_accepted',
            'canonical':{'path':str(canonical),'sha256':sha(canonical),'rows':1300,'episodes':141},
            'offline_training_view':{'path':str(view),'sha256':sha(view),'rows':1049,'episodes':141,'formally_activated':False},
            'new_admitted_rows':17,'new_admitted_episodes':4,'new_raw_review_verdicts':{'acceptable':17},
            'legacy_review_objections':'Retain prior34:33acceptable/1error with source efficiency decision; prior5:3acceptable/2error with original source decisions. No historical labels changed.',
            'sampling':'251 prior verify rows excluded only from offline view; 3 disputed blocks fully retained; all new110 since1190 retained; no weighted loss or938 activation.',
            'split':{'eligible_conditions':54,'quarantined_conditions':6,'demonstrated':14,'missing':40,'original_dev_test_instances_excluded':True,'heldout_definitions_inspected_and_mechanisms_shared':True},
            'mismatch_episodes':stats['mismatch_qualified_episodes'],'minimum_six_met':False,
            'known_gaps':['Second target/parameter mismatch episode; failure10 retained.','query4 exhaustion then safe handoff.','Alternative revocation structure, combined immediate recovery and low-supply cause deferred.','Current protocol17 measurement not executed; historical suites have no current-list credit.','No predeclared independent evaluation or generalization result.'],
            'format_audits_passed':True,'loader_new_process_resume_passed':True,
            'old1190_1195_1283_and1032_retained':True,'runtime_changed':False,'financial_guard_restored':False,
            'usage':{'teacher_five_conditions_calls':46,'teacher_actual_tokens':301318,'deepseek_calls':9,'deepseek_actual_tokens':admission['deepseek_actual_tokens'],'new_high_calls':0,'unknown_usage':0,'inflight':0,'platform_currency_bill_verified':False},
            'uniform17_package_prepared':str(measurement),'uniform17_executed':False,'unified17_accepted':False,
            'overall_mechanism_coverage_accepted':False,'final4b_overall_accepted':False,'accepted_for_sft':False,
            'dev42_started':False,'test_started':False,'sft_started':False,'formal_pointer_changed':False}
    write(OUT/'data_card.json',card)
    write(OUT/'pre_dev42_readiness.json',{'status':'NOT_READY_FOR_OVERALL_V21_ACCEPTANCE','data_increment_and_offline_file_checks_complete':True,
          'next_required_protocol_evidence':'Separate current17 measurement: local scope/input package prepared, execution adapter and separate exact egress approval still required.',
          'coverage_acceptance_limits':card['known_gaps'],'new_round_automatically_authorized':False,
          'data_card_sha256':sha(OUT/'data_card.json'),'canonical_sha256':sha(canonical),'view_sha256':sha(view),
          'hard_stop_before_dev42_base_evaluation':True,'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,'formal_pointer_present':False})
    evidence = {str(p):sha(p) for p in OUT.rglob('*') if p.is_file()}
    evidence.update({str(p):sha(p) for p in [Path(__file__).resolve(),oldconcerns,measurement/'manifest.json',REVIEW/'OPERATION_CLOSED.json',REVIEW/'report.json']})
    write(OUT/'evidence_registry.json',{'status':'local_delivery_frozen','files':evidence,'new_api_calls_during_closure':0})
    print(json.dumps({'status':card['status'],'canonical_rows':1300,'view_rows':1049,'episodes':141,'new_admitted':17,'deepseek_calls':9,'deepseek_actual_tokens':admission['deepseek_actual_tokens'],'accepted_for_sft':False}))

if __name__ == '__main__': main()
