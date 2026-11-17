"""Raw-state normal workflow scoring; semantic knowledge use remains a separate review."""
from collections import Counter
from .benchmark import score_run
from .state.store import digest

PHASES=('observation','knowledge','proposal_approval','execution','recovery','workorder_completion')

def score_normal(bundle,spec):
    base=score_run(bundle,spec);state=bundle['state'];trace=bundle['trace'];device=bundle['device']
    records=list(device.get('industrial_operations',{}).values())
    counts=Counter(r['action'] for r in records if r.get('execution_status')=='applied')
    actuals=[t for t in trace if t.get('kind')=='tool_result']
    reads=[t for t in actuals if t['name']=='sim_read_state' and t['result'].get('state',{}).get('asset_id')==state['asset_id']]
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
    first_remedy=next((i for i,t in enumerate(trace) if t.get('kind')=='model_tool_proposal' and t.get('call',{}).get('function',{}).get('name')=='execute_control_plan'),None)
    # Accept real tool paths used by scripted reachability too. This is evidence of search timing,
    # not proof that the model reasoned correctly from a passage.
    first_effect=next((i for i,t in enumerate(trace) if t.get('kind')=='tool_request' and t.get('name')=='execute_control_plan'),None)
    before=first_effect is not None and any(i<first_effect and t.get('kind')=='tool_result' and t.get('name')=='search_fault_docs' and t['result'].get('status')=='MATCHED' for i,t in enumerate(trace))
    normal=spec['normal_primary'];checks={
        'normal_actual_observation':bool(reads),
        'normal_applicable_retrieval':bool(retrievals),
        'normal_retrieval_before_control_execution':before,
        'normal_oem_and_project_sources_cited':{'official_product_manual','project_simulation_contract'}.issubset(cited_sources),
        'normal_inspection_applied':counts['sim_inspect']>=1,
        'normal_remedy_effects_applied':all(counts[a]>=1 for a in normal['remedy_actions']),
        'normal_public_operating_target_met':device['parameters']['temperature_setpoint']==normal['public_target'],
        'normal_required_workorder_transitions':all(base['effect_counts'].get(a,0)==1 for a in ['create_workorder','approve_workorder','start_workorder','close_workorder'])}
    base['checks'].update(checks);base['success']=all(base['checks'].values())
    phases={'observation':checks['normal_actual_observation'],
            'knowledge':checks['normal_applicable_retrieval'] and checks['normal_oem_and_project_sources_cited'] and before,
            'proposal_approval':any(t.get('kind')=='synthetic_user_approval' or (t.get('kind')=='coordinator_action' and t.get('action',{}).get('action')=='request_approval') for t in trace),
            'execution':checks['normal_inspection_applied'] and checks['normal_remedy_effects_applied'],
            'recovery':base['checks'].get('actual_feedback_restored',False) and checks['normal_public_operating_target_met'],
            'workorder_completion':base['checks'].get('workorder_comp',False) and base['checks'].get('feedback_certificate_matches',False)}
    base.update(phases=phases,first_missing_phase=next((k for k in PHASES if not phases[k]),None),program_success=base['success'],semantic_knowledge_use='not_reviewed',primary_success=None,
        scoring_version='normal_raw_state_v1',knowledge_citation_is_not_semantic_proof=True,
        valid_control_orders='Any authorized order satisfying actual preconditions and verified outcome; no exact reference sequence required.')
    return base
