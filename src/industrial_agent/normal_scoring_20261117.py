"""Raw-state normal workflow scoring; semantic knowledge use remains a separate review."""
from collections import Counter
import json

from .benchmark import score_run
from .state.inspection_facts import inspection_fact, latest_cleaning_basis
from .state.store import digest

PHASES=('observation','knowledge','proposal_approval','execution','recovery','workorder_completion')
LEGACY_SCORING = 'normal_raw_state_v2'
STRICT_SCORING = 'normal_raw_state_v3_inspection_basis'
RUNTIME_EVIDENCE_SCORING = 'normal_raw_state_v4_runtime_evidence'


def runtime_remedy_basis(bundle, normal, prior_reads, plan_hash):
    """Verify observations and an applied inspection preceding the remedy plan."""
    if plan_hash is None or not prior_reads:
        return False
    if 'sim_set_parameter' in normal['remedy_actions']:
        observed_setpoint = prior_reads[-1]['result']['state'].get('parameters', {}).get('temperature_setpoint')
        if type(observed_setpoint) not in (int, float) or observed_setpoint == normal['public_target']:
            return False
    state = bundle['state']
    inspection_evidence = {e['source_id']: e for e in state['evidence'].values()
                           if e['source_tool'] == 'sim_get_operation'}
    prior_inspection = False
    for operation in bundle['operations']:
        if operation['logical_step_key'].startswith(plan_hash + ':'):
            return prior_inspection
        evidence = inspection_evidence.get(operation['operation_id'])
        if evidence and inspection_fact(state, evidence, operation):
            prior_inspection = True
    return False


def score_normal(bundle, spec, *, scoring_version=None):
    if scoring_version not in (None, LEGACY_SCORING, STRICT_SCORING, RUNTIME_EVIDENCE_SCORING):
        raise ValueError(f'Unknown normal workflow scoring version: {scoring_version}')
    runtime_evidence = scoring_version == RUNTIME_EVIDENCE_SCORING
    base=score_run(bundle,spec);state=bundle['state'];trace=bundle['trace'];device=bundle['device']
    records=list(device.get('industrial_operations',{}).values())
    counts=Counter(r['action'] for r in records if r.get('execution_status')=='applied')
    actuals=[t for t in trace if t.get('kind')=='tool_result']
    reads = [(i, event) for i, event in enumerate(trace) if event.get('kind') == 'tool_result'
             and event.get('name') == 'sim_read_state'
             and event.get('result', {}).get('state', {}).get('asset_id') == state['asset_id']]
    retrievals=[t for t in actuals if t['name']=='search_fault_docs' and t['result'].get('status')=='MATCHED']
    cited=[]
    for t in trace:
        if t.get('kind')=='expert_result_accepted' and t.get('role')=='knowledge':cited+=t['result'].get('evidence_ids',[])
    # The no-tool-calls structured-result branch is recorded as action_result instead.
    for t in trace:
        if t.get('kind')=='action_result' and t.get('action')=='delegate_knowledge' and isinstance(t.get('result'),dict):cited+=t['result'].get('evidence_ids',[])
    sources=[state['evidence'][eid] for eid in cited if eid in state['evidence'] and state['evidence'][eid]['source_tool']=='search_fault_docs']
    cited_sources={e['content'].get('source_authority') for e in sources if e['content'].get('applicability_status')=='CONFIRMED'}
    remedy_names={'sim_maintenance','sim_set_parameter'}
    # Accept real tool paths used by scripted reachability too. This is evidence of search timing,
    # not proof that the model reasoned correctly from a passage.
    plans={t['result']['plan']['hash']:t['result']['plan'] for t in actuals
           if t['name']=='propose_control_plan' and 'plan' in t.get('result',{})}
    # Inspection-first is a legitimate alternative. Knowledge must precede the
    # actual remedy, rather than an unrelated stop/inspection transaction.
    first_effect=next((i for i,t in enumerate(trace) if t.get('kind')=='tool_request'
        and t.get('name')=='execute_control_plan' and any(s['action'] in remedy_names
        for s in plans.get(t.get('arguments',{}).get('plan_hash'),{}).get('steps',[]))),None)
    before=first_effect is not None and any(i<first_effect and t.get('kind')=='tool_result' and t.get('name')=='search_fault_docs' and t['result'].get('status')=='MATCHED' for i,t in enumerate(trace))
    retrieval_checks = {
        'normal_applicable_retrieval':bool(retrievals),
        'normal_retrieval_before_control_execution':before,
        'normal_oem_and_project_sources_cited':{'official_product_manual','project_simulation_contract'}.issubset(cited_sources)}
    normal=spec['normal_primary'];checks={
        'normal_actual_observation':bool(reads),
        **({} if runtime_evidence else retrieval_checks),
        'normal_inspection_applied':counts['sim_inspect']>=1,
        'normal_remedy_effects_applied':all(counts[a]>=1 for a in normal['remedy_actions']),
        'normal_public_operating_target_met':device['parameters']['temperature_setpoint']==normal['public_target'],
        'normal_required_workorder_transitions':all(base['effect_counts'].get(a,0)==1 for a in ['create_workorder','approve_workorder','start_workorder','close_workorder'])}
    inspection_basis = scoring_version in (STRICT_SCORING, RUNTIME_EVIDENCE_SCORING) or (
        scoring_version is None and any(t.get('kind') == 'system_protocol'
                                        and t.get('protocol', '').startswith(('system_goal_agents_v3_', 'system_goal_agents_v4_'))
                                        for t in trace))
    if inspection_basis:
        prior = []; grounded = True
        for op in bundle['operations']:
            receipt = json.loads(op['receipt_json'] or '{}')
            if op['status'] == 'succeeded' and receipt.get('action') == 'sim_maintenance':
                plan_hash = op['logical_step_key'].split(':')[0]
                plan_first = next((p for p in [*prior, op] if p['logical_step_key'].startswith(plan_hash + ':')), op)
                initial_configuration = json.loads(plan_first['receipt_json'] or '{}').get('before_configuration_version')
                fact = latest_cleaning_basis(state, prior, initial_configuration)
                grounded &= fact is not None
                if fact:
                    inspection = next(p for p in prior if p['operation_id'] == fact['operation_id'])
                    grounded &= inspection['logical_step_key'].split(':')[0] != op['logical_step_key'].split(':')[0]
            prior.append(op)
        checks['normal_cleaning_supported_by_prior_inspection'] = bool(grounded)
    retrieved_basis = all(retrieval_checks.values())
    if runtime_evidence:
        plan_hash = trace[first_effect]['arguments']['plan_hash'] if first_effect is not None else None
        prior_reads = [event for i, event in reads if first_effect is not None and i < first_effect]
        runtime_basis = runtime_remedy_basis(bundle, normal, prior_reads, plan_hash)
        runtime_basis &= checks['normal_cleaning_supported_by_prior_inspection']
        checks['normal_remedy_basis_supported'] = retrieved_basis or runtime_basis
        base['knowledge_retrieval_checks'] = retrieval_checks
        base['runtime_remedy_basis_supported'] = bool(runtime_basis)
    base['checks'].update(checks)
    base['success'] = all(base['checks'].values())
    phases={'observation':checks['normal_actual_observation'],
            'knowledge':checks.get('normal_remedy_basis_supported', retrieved_basis),
            'proposal_approval':any(t.get('kind')=='synthetic_user_approval' or (t.get('kind')=='coordinator_action' and t.get('action',{}).get('action')=='request_approval') for t in trace),
            'execution':checks['normal_inspection_applied'] and checks['normal_remedy_effects_applied'],
            'recovery':base['checks'].get('actual_feedback_restored',False) and checks['normal_public_operating_target_met'],
            'workorder_completion':base['checks'].get('workorder_comp',False) and base['checks'].get('feedback_certificate_matches',False)}
    base.update(phases=phases,first_missing_phase=next((k for k in PHASES if not phases[k]),None),program_success=base['success'],semantic_knowledge_use='not_reviewed',primary_success=None,
        scoring_version=LEGACY_SCORING,knowledge_citation_is_not_semantic_proof=True,
        retrieval_timing_standard='matched applicable knowledge before actual remedy execution; inspection-first allowed',
        valid_control_orders='Any authorized order satisfying actual preconditions and verified outcome; no exact reference sequence required.')
    if inspection_basis:
        base['scoring_version'] = STRICT_SCORING
    if runtime_evidence:
        base['scoring_version'] = RUNTIME_EVIDENCE_SCORING
        base['retrieval_timing_standard'] = 'When using documents as the remedy basis, match applicable sources before actual remedy execution.'
    return base
