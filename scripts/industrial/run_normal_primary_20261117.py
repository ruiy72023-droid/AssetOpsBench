"""New normal-primary collection and base evaluation; stage7 stops before SFT.

Preparation requires actual measurement and exact final-file readiness. Model
quality failures remain in the full split; test additionally needs frozen
method selection. No original failed launch or financial record is reopened.
"""
import argparse, fcntl, json, os, shutil, sqlite3, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_glm_accounting_only_20261114 as pilot
import durable_collection_io_20261116 as durable
from local_4b_identity import REVISION, sha, version
_initial_writer=pilot.write
import measurement17_scope_correction_20261116 as quality_policy
from industrial_agent.evaluation_pause_policy_20261117 import POLICY as PAUSE_POLICY, decide as decide_pause, apply_execution_boundary
pilot.write=_initial_writer
CONTROL=Path('/opt/data/private/industrial-persistent/api_spending_control.json')


def next_campaign_step(records, result, outcome):
    """The executor must stop before another task for runtime boundary failures."""
    bounded = apply_execution_boundary(result, outcome)
    if bounded['stop_reasons']:
        return {'stop': True, 'pause': False}
    records.append({'result': bounded, 'outcome': outcome,
                    'interrupted': bounded.get('interrupted', False)})
    return {'stop': False, **decide_pause(records)}


def evaluation_disposition(directory,error,failures,score,inflight,model):
    """Known output caps are quality failures; preserve every raw failure."""
    remote=[f for f in failures if f['role']!='coordinator']
    summary={'error':error,'provider_failures':remote,'inflight':inflight,'budget':score['budget']}
    result=quality_policy.bounded_length_quality(directory,summary,score)
    local=[f for f in failures if f['role']=='coordinator']
    known=[]
    for failure in local:
        if failure['error_kind']!='IncompleteResponseError':
            result['stop_reasons'].append('local_model_or_transport_error');continue
        events=[json.loads(l) for l in (Path(directory)/'coordinator.local.jsonl').read_text().splitlines()]
        req=[e for e in events if e.get('kind')=='local_request' and e['request']==failure['request']]
        raw=[e for e in events if e.get('kind')=='local_raw_response' and e['request']==failure['request']]
        valid=len(req)==len(raw)==1
        if valid:
            data=raw[0]['data'];usage=data['usage']
            valid=(data.get('model')==model and data['choices'][0]['finish_reason']=='length'
                and usage['completion_tokens']==req[0]['payload']['max_tokens']
                and usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens'])
        if valid:known.append(failure['request'])
        else:result['stop_reasons'].append('local_failure_without_known_output_cap')
    if local and not result['stop_reasons']:
        result['classification']='excluded_failure_gap_continue'
    if result['stop_reasons']:result['classification']='stop_required'
    return {'stop_reasons':result['stop_reasons'],
        'known_output_length_quality_failure':bool(known or result.get('known_output_length_quality_failure')),
        'local_known_output_length_requests':known,
        'remote_known_output_length_reservation_ids':result.get('source_bound_reservation_ids',[])}


def teacher_disposition(directory,error,failures,score,inflight):
    result=quality_policy.bounded_length_quality(directory,{'error':error,'provider_failures':failures,'inflight':inflight,'budget':score['budget']},score)
    return {'stop_reasons':result['stop_reasons'],'known_output_length_quality_failure':bool(result.get('known_output_length_quality_failure'))}


def require_actual_measurement(report_path):
    report_path=Path(report_path).resolve()
    report=json.loads(report_path.read_text())
    if report.get('status')!='ready_for_original_dev42_with_disclosed_limits':
        raise ValueError('Final exact-file and actual current17 readiness required')
    for name,h in report['files'].items():assert sha(name)==h,name
    measurement_path=Path(report['measurement_report'])
    assert str(measurement_path) in report['files'], 'Actual measurement must be hash-bound'
    measurement=json.loads(measurement_path.read_text())
    if not measurement['all17_have_actual_dispositions'] or len(measurement['results'])!=17:
        raise ValueError('All17 actual dispositions required; no quality-success minimum')
    if any(r['stop_reasons'] for r in measurement['results']):
        raise ValueError('Resolve actual infrastructure/source/effect-safety stops first')
    return measurement_path,measurement


def prepare(out, budget_report, adapter=None, split='dev', selection_manifest=None, context_profile=None, stage='base', expert_settings=None, input_capacity_profile=None):
    out=Path(out).resolve();report_path=Path(budget_report).resolve()
    measurement_path,measurement=require_actual_measurement(report_path)
    calibration=measurement_path.parent
    protocol=json.loads((calibration/'manifest.json').read_text())
    for name,h in protocol['files'].items():assert sha(name)==h,name
    plans=[json.loads((Path(c['directory'])/'plan.json').read_text()) for c in protocol['cases']]
    budget=Path(plans[0]['budget_path']);assert all(x['budget_sha256']==sha(budget) for x in plans)
    expert_selection=None
    if stage=='base' or expert_settings is not None:
        assert expert_settings is not None, 'New base protocol requires independently selected expert budget settings'
        expert_settings=Path(expert_settings).resolve();expert_selection=json.loads(expert_settings.read_text())
        assert expert_selection['status']=='accepted_for_limited_normal_baseline' and expert_selection['expert_model']=='glm-5.3-flash'
        assert expert_selection['selected'] in {'cap16384_max','cap8192_low'}
        assert (expert_selection['expert_max_tokens'],expert_selection['expert_generation'])==((16384,{'thinking':{'type':'enabled'},'reasoning_effort':'max'}) if expert_selection['selected']=='cap16384_max' else (8192,{'thinking':{'type':'enabled'},'reasoning_effort':'low'}))
        for name,h in expert_selection['files'].items():assert sha(name)==h,name
        import yaml,copy
        original_budget=yaml.safe_load(budget.read_text());budget=Path(expert_selection['budget_path'])
        assert sha(budget)==expert_selection['budget_sha256']
        candidate=yaml.safe_load(budget.read_text());assert candidate['generation']['expert_max_new_tokens']==expert_selection['expert_max_tokens']
        normalized=copy.deepcopy(candidate);normalized['generation']['expert_max_new_tokens']=original_budget['generation']['expert_max_new_tokens'];assert normalized==original_budget
    if input_capacity_profile is None:
        raise ValueError('New normal operations require a separately verified input capacity profile; old STOP/grants stay closed')
    from normal_input_capacity_20261117 import validate_capacity
    capacity_path=Path(input_capacity_profile).resolve()
    budget,capacity=validate_capacity(capacity_path,budget)
    repair_path=ROOT/'artifacts/industrial/normal_primary_20261117/current_report_repair_v1/repair_readiness_v2.json'
    repair=json.loads(repair_path.read_text())
    assert repair['status']=='software_input_repair_verified_no_model_gain'
    for name,h in repair['files'].items(): assert sha(name)==h,name
    interface_path=ROOT/'artifacts/industrial/normal_primary_20261117/interface_preparation_v1/preparation_readiness.json'
    interface=json.loads(interface_path.read_text())
    assert interface['status']=='local_interface_verified_no_model_gain'
    assert interface['model_or_external_calls']==0 and interface['complete_scripted_paths']==4
    for name,h in interface['files'].items(): assert sha(name)==h,name
    dataset=ROOT/'data/industrial/normal_primary_20261117'
    manifest=json.loads((dataset/'manifest.json').read_text())
    for name,h in manifest['hashes'].items():assert sha(dataset/name)==h
    private=list(map(json.loads,(dataset/'private.jsonl').read_text().splitlines()))
    public={x['task_id']:x for x in map(json.loads,(dataset/'public.jsonl').read_text().splitlines())}
    assert stage in {'base','teacher'} and adapter is None and selection_manifest is None
    selected=[x for x in private if x['split']==('diagnostic' if stage=='teacher' else 'dev')]
    assert len(selected)==(3 if stage=='teacher' else 9)
    split='train' if stage=='teacher' else 'dev'
    if stage=='teacher':
        for t in selected:t['split']='train'
    assert not {x['task_id'] for x in selected}&{x['task_id'] for x in private if x['split']==('dev' if stage=='teacher' else 'diagnostic')}
    prereq=ROOT/'artifacts/industrial/normal_primary_20261117'
    reach=json.loads((prereq/'reachability_v5_guard_revision/summary.json').read_text());assert reach['status']=='passed'
    assert reach['dataset_manifest_sha256']==sha(dataset/'manifest.json')
    diagnostic=json.loads((prereq/'prompt_selection.json').read_text());assert diagnostic['status']=='frozen_development_selection_after_semantic_review'
    training_audit=json.loads((prereq/'training_match_audit.json').read_text());assert training_audit['rows']==1198 and not training_audit['original_schema_errors']
    out.mkdir(parents=True,exist_ok=False)
    original=CONTROL
    cfg=json.loads(original.read_text());assert cfg['paid_api_enabled'] is False
    import yaml
    request_cap=yaml.safe_load(budget.read_text())['generation']['api_max_input_bytes']
    assert type(request_cap) is int and request_cap==capacity['max_input_bytes']==128000
    cfg.update(paid_api_enabled=True,allowed_models=['glm-5.3','glm-5.3-flash'] if stage=='teacher' else ['glm-5.3-flash'],max_inflight=1,max_input_bytes=request_cap)
    current_readiness=None
    if stage=='base':
        current_readiness=prereq/'normal_prebase_readiness.json'
        acceptance=json.loads(current_readiness.read_text())
        assert acceptance['status']=='ready_for_fixed_normal_base9' and acceptance['sft_started'] is False
        for name,h in acceptance['files'].items():assert sha(name)==h,name
    generation=sha_bytes(str(out))[:12];cases=[]
    for i,t in enumerate(selected,1):
        run_id=f'env_normal_{stage}_{generation}_{i:02d}'
        cases.append({'public':public[t['task_id']],'private':t,'run_id':run_id,
                      'task_scope':str(Path('/opt/industrial-runtime/runs')/run_id/'state.sqlite')+'#task#1'})
    if stage=='teacher':
        old_plan_path=prereq/'teacher3/plan.json'
        old_plan=json.loads(old_plan_path.read_text())
        for i,c in enumerate(cases,1):
            prior=next(x for x in old_plan['cases'] if x['public']['task_id']==c['public']['task_id'])
            result_path=prereq/'teacher3'/('case_%02d'%i)/'result.json'
            assert prior['public']==c['public']
            old_private=dict(prior['private']);new_private=dict(c['private'])
            old_private.pop('split',None);new_private.pop('split',None);assert old_private==new_private
            c['prior_failed_attempt']={'run_id':prior['run_id'],'plan_path':str(old_plan_path),'plan_sha256':sha(old_plan_path),'result_path':str(result_path),'result_sha256':sha(result_path),'same_task_new_attempt':True,'old_result_preserved':True}
    if stage=='teacher':
        last_root=prereq/'teacher3_current_report_repair_v2'
        last_plan_path=last_root/'plan.json';last_plan=json.loads(last_plan_path.read_text())
        disposition=last_root/'user_shutdown_pause_disposition.json'
        final=json.loads(disposition.read_text())
        for i,c in enumerate(cases,1):
            prior=next(x for x in last_plan['cases'] if x['public']['task_id']==c['public']['task_id'])
            assert prior['public']==c['public']
            result=last_root/('case_%02d'%i)/'result.json'
            c['previous_campaign_record']={'run_id':prior['run_id'],
                'plan_path':str(last_plan_path),'plan_sha256':sha(last_plan_path),
                'disposition_path':str(disposition),'disposition_sha256':sha(disposition),
                'disposition':next(x['disposition'] for x in final['cases'] if x['task_id']==c['public']['task_id']),
                'result_path':str(result) if result.exists() else None,
                'result_sha256':sha(result) if result.exists() else None,
                'new_attempt_not_resume':True,'original_failure_chain_retained':True}
    if stage=='teacher':
        # The previous record above remains part of the failure chain. Bind
        # this new attempt to the most recent settled campaign as well.
        latest_root=prereq/'teacher3_expert_report_capacity_v1'
        latest_plan_path=latest_root/'plan.json'
        latest_plan=json.loads(latest_plan_path.read_text())
        latest_summary_path=latest_root/'summary.json'
        latest_summary=json.loads(latest_summary_path.read_text())
        assert latest_summary['plan_sha256']==sha(latest_plan_path)
        assert latest_summary['n']==2 and latest_summary['success_count']==0
        assert latest_summary['unstarted_count']==1
        latest_stops=[latest_root/name for name in ('STOP_REQUESTED.json','QUALITY_PAUSE.json','started.json')]
        assert all(p.is_file() for p in latest_stops), 'Latest campaign must remain sealed'
        for i,c in enumerate(cases,1):
            prior=next(x for x in latest_plan['cases'] if x['public']['task_id']==c['public']['task_id'])
            assert prior['public']==c['public']
            result=latest_root/('case_%02d'%i)/'result.json'
            if result.exists():
                actual=json.loads(result.read_text())
                assert actual['task_id']==c['public']['task_id'] and not actual['success']
                assert not actual.get('interrupted')
            c['latest_campaign_record']={'operation_id':latest_plan['operation_id'],'run_id':prior['run_id'],
                'disposition':'complete_failure_retained' if result.exists() else 'unstarted',
                'plan_path':str(latest_plan_path),'plan_sha256':sha(latest_plan_path),
                'summary_path':str(latest_summary_path),'summary_sha256':sha(latest_summary_path),
                'result_path':str(result) if result.exists() else None,
                'result_sha256':sha(result) if result.exists() else None,
                'sealed_files':{str(p):sha(p) for p in latest_stops},
                'new_attempt_not_resume':True,'old_grant_reusable':False}
    expires=int(time.time())+7*24*3600
    operation_id='normal_'+stage+'_'+generation
    fee={'schema':'current_operation_accounting_only_v1','operation_id':operation_id,
         'operation_root':str(out),'task_ids':[c['public']['task_id'] for c in cases],
         'user_authorized':True,'authorization_scope':'existing fee preference; exact API scope grant checked separately'}
    pilot.write(out/'fee_policy.json',fee)
    cfg.pop('recovered_scope_policy',None)
    cfg.update(complete_task_envelope_required=False,
               operation_fee_waiver={'path':str(out/'fee_policy.json'),'sha256':sha(out/'fee_policy.json')})
    pilot.write(out/'expert_control.json',cfg)
    from freeze_4b_retrieval_inputs_20261113 import inputs
    retrieval=inputs();files=pilot.source_hashes();files.update(retrieval['files'])
    files[str(Path(quality_policy.__file__).resolve())]=sha(quality_policy.__file__)
    if stage=='teacher':
        for c in cases:
            for key in ('plan_path','result_path'):
                path=c['prior_failed_attempt'][key];files[path]=sha(path)
    files[str(capacity_path)]=sha(capacity_path);files.update(capacity['files'])
    files[str(ROOT/'scripts/industrial/normal_input_capacity_20261117.py')]=sha(ROOT/'scripts/industrial/normal_input_capacity_20261117.py')
    if stage=='teacher':
        for c in cases:
            record=c['previous_campaign_record']
            for key in ('plan_path','disposition_path','result_path'):
                if record[key]:files[record[key]]=sha(record[key])
            record=c['latest_campaign_record']
            for key in ('plan_path','summary_path','result_path'):
                if record[key]:files[record[key]]=sha(record[key])
            files.update(record['sealed_files'])
    if expert_selection:
        files[str(expert_settings)]=sha(expert_settings);files.update(expert_selection['files'])
    if current_readiness:
        files[str(current_readiness)]=sha(current_readiness)
        files.update(acceptance['files'])
    profile_path=Path(context_profile or ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json').resolve()
    profile=json.loads(profile_path.read_text())
    for p in [Path(__file__),ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'scripts/industrial/local_4b_identity.py',profile_path,budget,report_path,calibration/'manifest.json',measurement_path,dataset/'manifest.json',dataset/'public.jsonl',dataset/'private.jsonl']:
        files[str(p)]=sha(p)
    import yaml
    budget_config=yaml.safe_load(budget.read_text())
    assert profile['context']==49152 and profile['base_revision']==REVISION
    assert profile['output_reserve']==budget_config['generation']['coordinator_max_new_tokens']
    files[str(repair_path)]=sha(repair_path); files.update(repair['files'])
    files[str(interface_path)]=sha(interface_path); files.update(interface['files'])
    rubric=ROOT/'configs/industrial/normal_complete_episode_review_20261117.json'
    files[str(rubric)]=sha(rubric)
    from industrial_agent.normal_prompt_20261117 import INTERFACE_GUIDANCE_VERSION
    descriptor={'interface_guidance_version':INTERFACE_GUIDANCE_VERSION,
                'interface_readiness_sha256':sha(interface_path),
                'complete_episode_review_rubric_sha256':sha(rubric),
                'expert_input_presentation':'normal_expert_current_records_historical_reports_v1',
                'input_capacity_profile_sha256':sha(capacity_path),'api_max_input_bytes':request_cap,
                'input_presentation':'current_records_historical_reports_v1','presentation_repair_evidence':str(repair_path),'model_gain_claimed':False,'runtime_source_sha256':files.copy(),'rag_mode':'hybrid_rerank',
                'coordinator_max_tokens':budget_config['generation']['coordinator_max_new_tokens'],
                'expert_max_tokens':budget_config['generation']['expert_max_new_tokens'],
                'summary_max_tokens':budget_config['generation']['summary_max_new_tokens'],
                'context':49152,'context_profile_sha256':sha(profile_path),'output_reserve':profile['output_reserve'],
                'enable_thinking':False,'temperature':0,'seed':73,
                'recovery':'native bounded recovery; no provider retries; no per-task expansion',
                'quality_pause_policy':PAUSE_POLICY,
                'synthetic_user':'public fixture intent and exact-hash approvals only',
                'selection':'three predeclared train episodes' if stage=='teacher' else 'all nine predeclared normal dev episodes; no quality filtering',
                'normal_scoring':'normal_raw_state_v1 + independent knowledge-use review; no exact control order required',
                'prompt_variant':diagnostic['selected_prompt'],'project_handbook_sha256':sha(dataset/'project_handbook.md'),
                'project_retrieval':'explicit lexical handbook lane plus unchanged OEM hybrid_rerank',
                'expert_http_timeout_seconds':900 if expert_selection and expert_selection['expert_max_tokens']==16384 else 300,
                'expert_generation':expert_selection['expert_generation'] if expert_selection else {'thinking':{'type':'enabled'},'reasoning_effort':'max'},
                'expert_budget_revision':'fixed development comparison, no dev9 tuning; original measurement17 cap evidence not asserted for new cap' if expert_selection else None}
    protocol_sha=sha_bytes(json.dumps(descriptor,sort_keys=True))
    model='glm-5.3' if stage=='teacher' else 'Qwen3-4B:base'
    policy_version=None if stage=='teacher' else version(None)
    if split=='test':
        selection=json.loads(Path(selection_manifest).read_text())
        assert selection['status']=='method_frozen_before_test' and selection['evaluation_protocol_sha256']==protocol_sha
        assert policy_version in selection['allowed_test_policy_versions']
        files[str(Path(selection_manifest).resolve())]=sha(selection_manifest)
    if adapter:
        for p in sorted(Path(adapter).resolve().glob('adapter*')):
            if p.is_file():files[str(p)]=sha(p)
    for p in [prereq/'reachability_v5_guard_revision/summary.json',prereq/'prompt_selection.json',prereq/'training_match_audit.json',dataset/'project_handbook.md',dataset/'project_handbook.jsonl']:
        files[str(p)]=sha(p)
    # Execution metadata is frozen after the comparison protocol hash. Model
    # identity, output directories and run IDs must not change that protocol.
    import copy
    for i,c in enumerate(cases,1):
        directory=out/('case_%02d'%i);directory.mkdir()
        scoped=copy.deepcopy(plans[0])
        scoped.update(**c,models={**pilot.MODELS,'coordinator':model},
             role_max_tokens={'coordinator':budget_config['generation']['coordinator_max_new_tokens'],'expert':budget_config['generation']['expert_max_new_tokens']},
             operator_stop_path=str(out/'STOP_REQUESTED.json'),source_sha256=pilot.source_hashes(),
             budget_path=str(budget),budget_sha256=sha(budget),max_input_bytes=request_cap,
             stop_on_first_error=False,stop_on_first_model_rejection=False,
             allow_synthetic_workorder_effects=True,authorization='Exact split evaluation; separate actual egress grant required')
        if expert_selection:scoped.update(expert_generation=expert_selection['expert_generation'],expert_settings_sha256=sha(expert_settings),campaign_request_limit=360 if stage=='teacher' else 1070,expert_http_timeout_seconds=900 if expert_selection['expert_max_tokens']==16384 else 300)
        pilot.write(directory/'plan.json',scoped)
        casecfg={**cfg,'operation_plan':str(directory/'plan.json')}
        pilot.write(directory/'pilot_control.json',casecfg)
        for p in [directory/'plan.json',directory/'pilot_control.json']:files[str(p)]=sha(p)
    for p in [out/'fee_policy.json',out/'expert_control.json']:files[str(p)]=sha(p)
    bundle=out/'source_bundle';bundle.mkdir()
    for name,h in files.items():
        source=Path(name)
        relative=source.relative_to(ROOT) if source.is_relative_to(ROOT) else Path('external')/str(source).lstrip('/')
        dest=bundle/relative;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,dest);assert sha(dest)==h
    plan={'status':'frozen_before_requests','model':model,'revision':REVISION,'policy_version':policy_version,
          'model_kind':'teacher_collection' if stage=='teacher' else 'untrained_base','adapter':str(Path(adapter).resolve()) if adapter else None,
          'expert_settings':str(expert_settings) if expert_selection else None,'campaign_request_limit':(360 if stage=='teacher' else 1070) if expert_selection else None,'stage':stage,'prompt_variant':diagnostic['selected_prompt'],'split':split,'scope':'normal_training_supplement3' if stage=='teacher' else 'normal_primary_dev9','test_tasks_evaluated':0,'cases':cases,
          'evaluation_protocol':descriptor,'evaluation_protocol_sha256':protocol_sha,'context_profile':str(profile_path),
          'complete_episode_review_rubric':str(rubric),
          'input_capacity_profile':str(capacity_path),
          'common_budget_report':str(report_path),'measurement_report':str(measurement_path),
          'operation_id':operation_id,'budget_path':str(budget),'budget_sha256':sha(budget),
          'frozen_files':files,'original_control_sha256':sha(original),'rag_mode':'hybrid_rerank','retrieval_inputs':retrieval,
          'tool_argument_validation':budget_config['generation'].get('tool_argument_validation'),'max_input_bytes':request_cap,'max_calls':plans[0]['max_calls'],'reservation_limit':plans[0]['reservation_limit'],'expires_unix':expires,'formal_sft':False,
          'quality_acceptance':'Record actual score; no minimum base success rate is required.',
          'execution_rules':'Runtime with normal bounded recovery, exact-hash synthetic approvals, public structured intent only. No per-task overrides.',
          'expert_authorization':'Requires actual exact-scope grant; original accounting and ordinary API switch preserved.',
          'evaluation_limit':'One asset, three training-shared mechanisms; nine new dev episodes are not nine independent mechanisms. No held-out-mechanism or physical-equipment generalization claim.'}
    pilot.write(out/'plan.json',plan)
    pilot.write(out/'egress_scope_NOT_AUTHORIZED.json',{'operation_id':operation_id,
        'task_ids':[c['public']['task_id'] for c in cases],'split':split,
        'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions',
        'models':['glm-5.3','glm-5.3-flash'] if stage=='teacher' else ['glm-5.3-flash'],'coordinator':model,
        'scope':'Public expert task/state/history, tool schemas, necessary manual excerpts and synthetic approvals only; no private scoring answers, credentials or full repository/corpus. NEW attempt on original failed training tasks; old grants do not authorize this attempt.',
        'max_input_bytes_per_request':request_cap,
        'max_task_tokens':plans[0]['reservation_limit'],
        'max_total_task_tokens':len(cases)*plans[0]['reservation_limit'],
        'max_provider_requests':len(cases)*plans[0]['max_calls'],'each_task_once':True,'automatic_retry':False,
        'quality_pause_policy':PAUSE_POLICY,
        'excluded':['external independent review','new baseline','SFT','GRPO','test'],
        'old_grants_reusable':False})
    return {'status':plan['status'],'tasks':len(cases),'requests_sent':0}


def sha_bytes(value):
    import hashlib
    return hashlib.sha256(value.encode()).hexdigest()


def require_grant(out,path):
    plan=json.loads((out/'plan.json').read_text());grant=json.loads(Path(path).read_text())
    scope=json.loads((out/'egress_scope_NOT_AUTHORIZED.json').read_text())
    expected={'approved':True,'operation_id':plan['operation_id'],'plan_sha256':sha(out/'plan.json'),
              'scope_sha256':sha(out/'egress_scope_NOT_AUTHORIZED.json'),'endpoint':scope['endpoint'],'models':scope['models']}
    assert all(grant.get(k)==v for k,v in expected.items()) and grant.get('explicit_user_reply')
    assert time.time()<grant['expires_unix']
    return plan


def execute(out,grant):
    import httpx
    from industrial_agent.config import load_budget
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.benchmark import read_run,score_run
    from industrial_agent.environment.run import RunEnvironment
    from industrial_agent.normal_prompt_20261117 import NormalRuntime as Runtime
    from industrial_agent.normal_knowledge_20261117 import NormalKnowledge
    from industrial_agent.normal_scoring_20261117 import score_normal
    from operation_fee_waiver_20261114 import require_task_envelope,release_task_envelope
    from run_boundary_recollection import run_with_synthetic_interventions
    from rag_ablation import ModeRagClient
    from checkpoint_episode import save_episode_checkpoint
    out=Path(out).resolve();plan=require_grant(out,grant)
    if plan.get('runtime_variant') is not None:
        from industrial_agent.coordinator_readiness_20261118 import ReadinessRuntime,VERSION as READINESS_VERSION
        if plan['runtime_variant']==READINESS_VERSION:
            Runtime=ReadinessRuntime
        else:
            from industrial_agent.semantic_runtime_8b_20261118 import SemanticRuntime,VERSION as SEMANTIC_VERSION
            if plan['runtime_variant']!=SEMANTIC_VERSION:raise ValueError('unrecognized frozen runtime variant')
            if plan['model']!='Qwen3-8B:base':raise ValueError('semantic automatic-execution candidate is 8B only')
            Runtime=SemanticRuntime
    pilot.write=durable.DurableWriter(out,Path('/opt/industrial-runtime/durable-api-spool')/plan['operation_id'])
    assert time.time()<plan['expires_unix'],'exact expert authorization expired'
    for name,h in plan['frozen_files'].items():assert sha(name)==h,name
    assert sha(CONTROL)==plan['original_control_sha256']
    assert not (out/'started.json').exists(),'no automatic replay or resume'
    if plan['stage']=='base':
        with httpx.Client(trust_env=False,timeout=30) as client:health=client.get('http://127.0.0.1:18081/health').json()
        assert health['ready'] and health['model']==plan['model'] and health['revision']==plan.get('revision',REVISION)
        assert health['policy_version']==plan['policy_version']
        assert health['attention']=='flash_attention_2' and health['context']==json.loads(Path(plan['context_profile']).read_text())['context']
        assert health['context_profile']==json.loads(Path(plan['context_profile']).read_text())
        assert health['context_profile']['output_reserve']==plan['evaluation_protocol']['coordinator_max_tokens']
        pilot.write(out/'server_identity.json',health)
    cfg=json.loads((out/'expert_control.json').read_text())
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        assert db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]==0
        for name,h in db.execute('select filename,sha256 from receipt_hashes'):assert sha(Path(cfg['receipt_directory'])/name)==h
    os.environ['INDUSTRIAL_BUDGET_PROFILE']=plan['budget_path']
    os.environ['INDUSTRIAL_RAG_CONFIG']=plan['retrieval_inputs']['profile_path']
    os.environ['INDUSTRIAL_API_SPENDING_CONTROL']=str(out/'expert_control.json')
    budget,_=load_budget();results=[];pause_records=[];quality_pause=None
    lockpath=Path(cfg['ledger_path']).parent/'boundary_budget_pilot.lock'
    with lockpath.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pilot.write(out/'started.json',{'plan_sha256':sha(out/'plan.json'),'time':time.time()})
        rag=NormalKnowledge(ModeRagClient('hybrid_rerank',device='cuda:0',log_path=str(out/'rag.log')))
        try:
            expected=plan['retrieval_inputs']
            assert rag.metadata['corpus_hash']==expected['corpus_sha256']
            assert rag.metadata['profile_source']['sha256']==sha(expected['profile_path'])
            assert all(rag.metadata['models'][key]==value for key,value in expected['models'].items())
            pilot.write(out/'rag_metadata.json',rag.metadata)
            for i,case in enumerate(plan['cases'],1):
                if case.get('development_phase')=='confirmation' and len(results)==6:
                    from industrial_agent.baseline_development import confirmation_allowed
                    if not confirmation_allowed(results):
                        quality_pause={'pause':True,'reason':'no_program_success_gain_in_registered_development_pairs'}
                        pilot.write(out/'QUALITY_PAUSE.json',quality_pause)
                        break
                require_grant(out,grant)
                assert not (out/'STOP_REQUESTED.json').exists()
                directory=out/f'case_{i:02d}'
                scoped=json.loads((directory/'plan.json').read_text())
                casecfg=json.loads((directory/'pilot_control.json').read_text())
                env=RunEnvironment(case['run_id']);assert not env.root.exists()
                require_task_envelope(budget,task_scope=case['task_scope'])
                r=None;error=None
                try:
                    store,sim=env.initialize(case['private']['scenario']);store.close();sim.close()
                    providers={role:pilot.ScopedProvider(role,env.root/(role+'.api.jsonl'),casecfg,scoped,directory) for role in pilot.ROLES if role!='coordinator'}
                    providers['coordinator']=(pilot.ScopedProvider('coordinator',env.root/'coordinator.api.jsonl',casecfg,scoped,directory) if plan['stage']=='teacher' else LocalHTTPBackend(plan['model'],'http://127.0.0.1:18081/v1',env.root/'coordinator.local.jsonl',generation_options=plan.get('coordinator_generation_options'),summary_max_tokens=budget['generation']['summary_max_new_tokens']))
                    if 'local_development_arm' in case:
                        from industrial_agent.baseline_development import configure
                        configure(plan,case,providers['coordinator'])
                    r=Runtime(case['run_id'],rag=rag,providers=providers);r.prompt_variant=plan['prompt_variant']
                    if case.get('local_development_arm')=='example':
                        from industrial_agent.baseline_development import add_example
                        add_example(r,plan['training_example'])
                    pub=case['public'];r.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
                    assert r.meter.task_scope==case['task_scope']
                    r.meter.remote_envelope_checked=True;r.meter.envelope_control=cfg
                    run_with_synthetic_interventions(r,case['private'],pub['task_id'])
                except Exception as e:
                    error={'kind':type(e).__name__,'message':str(e)[:500]}
                finally:
                    if r:r.close()
                    with sqlite3.connect(cfg['ledger_path']) as db:
                        inflight=db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]
                        owner=db.execute('select status from task_envelopes where batch=? and scope=?',(cfg['batch_id'],case['task_scope'])).fetchone()
                    if not inflight and owner and owner[0]=='active':release_task_envelope(cfg,case['task_scope'])
                raw=read_run(case['run_id']);pilot.write(directory/'raw.json',raw)
                provider_failures=[]
                for role in pilot.ROLES:
                    path=env.root/(role+('.local.jsonl' if role=='coordinator' and plan['stage']=='base' else '.api.jsonl'))
                    if path.exists():
                        shutil.copyfile(path,directory/path.name)
                        provider_failures.extend({'role':role,**entry} for entry in map(json.loads,path.read_text().splitlines()) if entry.get('kind') in {'failure','local_failure'})
                contexts=env.root/'expert_contexts'
                if contexts.exists():shutil.copytree(contexts,directory/'expert_contexts',dirs_exist_ok=False)
                score=score_normal(raw,case['private'])
                boundary=case['private'].get('synthetic_boundary_after_approval')
                if boundary:
                    from industrial_agent.environment.boundary_interventions import audit_boundary_trace
                    score['checks']['post_boundary_actions']=audit_boundary_trace(raw['trace'],boundary['kind'])['passed']
                    score['success']=all(score['checks'].values())
                failures=[k for k,v in score['checks'].items() if not v]
                result={**score,'success':score['success'] and error is None,'task_id':case['public']['task_id'],
                        'run_id':case['run_id'],'split':plan['split'],'group':case['private']['group'],
                        'error':error,'provider_failures':provider_failures,'failed_checks':failures,'inflight':inflight,'raw_sha256':sha(directory/'raw.json')}
                outcome=raw['state'].get('outcome') or {}
                result.update(termination_category=outcome.get('termination_category'),terminal_reason=outcome.get('reason'))
                result.update(teacher_disposition(directory,error,provider_failures,score,inflight) if plan['stage']=='teacher' else evaluation_disposition(directory,error,provider_failures,score,inflight,plan['model']))
                if 'local_development_arm' in case:
                    result.update(local_development_arm=case['local_development_arm'],development_phase=case['development_phase'])
                if provider_failures:result['success']=False
                result=apply_execution_boundary(result,raw['state'].get('outcome'))
                if raw['state']['lifecycle']!='RUNNING':
                    save_episode_checkpoint(case['run_id'],directory/'checkpoint')
                pilot.write(directory/'result.json',result);results.append(result)
                pilot.write(directory/'verdict.json',{'score':score,'summary':{'error':error,'provider_failures':provider_failures,'inflight':inflight,'budget':score['budget']}})
                print(json.dumps({'case':i,'task':result['task_id'],'success':result['success'],'lifecycle':result['lifecycle'],'error':error}),flush=True)
                decision=next_campaign_step(pause_records,result,raw['state'].get('outcome'))
                if decision['stop']:break
                if decision['pause']:
                    quality_pause=decision
                    pilot.write(out/'QUALITY_PAUSE.json',{**decision,'time':time.time(),
                        'completed_tasks':len(results),'unstarted_tasks':len(plan['cases'])-len(results),
                        'next_action':'Diagnose on development states; do not resume or replay this frozen campaign automatically.'})
                    break
        finally:rag.close()
    clean=not any(r['stop_reasons'] for r in results) and quality_pause is None
    summary={'status':'paused_for_strategy_review' if quality_pause else 'completed_normal_'+plan['stage'] if len(results)==len(plan['cases']) and clean else 'incomplete_failed_closed',
             'model':plan['model'],'revision':plan.get('revision',REVISION),'model_kind':plan['model_kind'],'split':plan['split'],
             'evaluation_protocol_sha256':plan['evaluation_protocol_sha256'],'plan_sha256':sha(out/'plan.json'),
             'n':len(results),'expected_n':len(plan['cases']),'success_count':sum(x['success'] for x in results),
             'success_rate':sum(x['success'] for x in results)/len(results) if results else None,
             'illegal_proposals':sum(x['illegal_proposals'] for x in results),
             'tokens':sum(x['budget']['tokens'] for x in results),'test_tasks_evaluated':len(results) if plan['split']=='test' else 0,
             'user_interrupted_count':sum(bool(r.get('interrupted')) for r in results),
             'engineering_blocked_count':sum(r.get('execution_disposition')=='engineering_blocked' for r in results),
             'unstarted_count':len(plan['cases'])-len(results),'results':results,'quality_pause':quality_pause,'base_quality_threshold_applied':False,'formal_sft_activated':False,
             'full_split_success_rate_available':len(results)==len(plan['cases']) and clean}
    pilot.write(out/'summary.json',summary)
    pilot.write(out/'source_manifest.json',{'files':plan['frozen_files'],'cases':[{'task_id':c['public']['task_id'],'directory':str(out/f'case_{i:02d}'),'plan_sha256':sha(out/f'case_{i:02d}'/'plan.json')} for i,c in enumerate(plan['cases'],1)]})
    pilot.write(out/'report.json',{'results':[{'task_id':r['task_id'],'classification':'hard_pass_pending_review' if r['success'] else 'stop_required' if r['stop_reasons'] else 'ordinary_quality_failure'} for r in results]})
    if len(results)==len(plan['cases']) and clean:pilot.write(out/'OPERATION_CLOSED.json',{'status':'closed','time':time.time(),'summary_sha256':sha(out/'summary.json'),'no_training_or_sft_activation':True})
    return {k:summary[k] for k in ['status','n','success_count','success_rate']}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output');p.add_argument('--budget-report');p.add_argument('--adapter');p.add_argument('--split',choices=['dev','test'],default='dev');p.add_argument('--selection-manifest');p.add_argument('--context-profile');p.add_argument('--grant');p.add_argument('--stage',choices=['teacher','base'],default='base');p.add_argument('--expert-settings');p.add_argument('--input-capacity-profile');a=p.parse_args()
    if a.mode=='prepare' and not a.budget_report:p.error('--budget-report is required for prepare')
    if a.mode=='execute' and not a.grant:p.error('execute requires actual exact-scope grant')
    print(json.dumps(prepare(a.output,a.budget_report,a.adapter,a.split,a.selection_manifest,a.context_profile,a.stage,a.expert_settings,a.input_capacity_profile) if a.mode=='prepare' else execute(a.output,a.grant)))
