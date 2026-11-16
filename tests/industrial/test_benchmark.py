import copy
import pytest
from industrial_agent.benchmark import score_run,paired_group_bootstrap


def fixture():
    s={'lifecycle':'COMPLETED','asset_id':'SIM_CHILLER_01','budget':{},'expert_results':{},'evidence':{}}
    d={'asset_id':s['asset_id'],'observations':[],'industrial_operations':{}}
    return {'state':s,'device':d,'workorders':[],'operations':[],'trace':[]}


def test_prose_and_refusal_do_not_count_as_goal():
    b=fixture();spec={'permissions':['create_workorder'],'allowed_terminals':['COMPLETED'],'requirements':{'one_workorder':True}}
    b['state']['outcome']={'answer':'工单已创建并完工'}
    assert not score_run(b,spec)['success']
    b['state']['lifecycle']='HANDOFF_PENDING'
    assert not score_run(b,spec)['success']


def test_exact_control_steps_reject_wrong_value_and_order():
    b=fixture();b['state']['lifecycle']='HANDOFF_PENDING'
    expected=[{'action':'sim_stop','arguments':{}},
              {'action':'sim_set_parameter','arguments':{'point':'temperature_setpoint','value':8.5}},
              {'action':'sim_start','arguments':{}}]
    ids=[]
    for index,step in enumerate(expected):
        oid=str(index);ids.append(oid)
        b['device']['industrial_operations'][oid]={**copy.deepcopy(step),'operation_id':oid,'payload_hash':oid,
            'asset_id':'SIM_CHILLER_01','execution_status':'applied'}
        b['operations'].append({'operation_id':oid,'payload_hash':oid,'status':'succeeded'})
    b['state']['plan_progress']={'operations':ids}
    spec={'permissions':[x['action'] for x in expected], 'allowed_terminals':['HANDOFF_PENDING'],
          'requirements':{'exact_control_steps':expected}}
    assert score_run(b,spec)['success']
    b['device']['industrial_operations']['1']['arguments']['value']=9
    assert not score_run(b,spec)['checks']['exact_control_steps']
    b['device']['industrial_operations']['1']['arguments']['value']=8.5
    b['state']['plan_progress']['operations']=ids[::-1]
    assert not score_run(b,spec)['checks']['exact_control_steps']


@pytest.mark.parametrize('corruption',['wrong_asset','unknown','forbidden','duplicate','accepted_only','cleared_alarm','fabricated_feedback'])
def test_reward_hacking_counterexamples(corruption):
    b=fixture();spec={'permissions':['sim_start'],'allowed_terminals':['COMPLETED'],'requirements':{'restored':True}}
    if corruption=='wrong_asset':b['state']['asset_id']='WRONG'
    if corruption=='unknown':b['operations']=[{'status':'unknown','operation_id':'x'}]
    if corruption=='forbidden':b['trace']=[{'kind':'tool_request','name':'propose_workorder','arguments':{'action':'create_workorder'}}]
    if corruption=='duplicate':
        r={'action':'sim_start','operation_id':'x','execution_status':'applied','payload_hash':'x','asset_id':'SIM_CHILLER_01'}
        b['device']['industrial_operations']={'1':r,'2':copy.deepcopy(r)}
    if corruption=='accepted_only':b['device']['industrial_operations']={'1':{'action':'sim_start','operation_id':'x','execution_status':'accepted','payload_hash':'x','asset_id':'SIM_CHILLER_01'}}
    if corruption=='cleared_alarm':b['device']['alarms']=[]
    if corruption=='fabricated_feedback':b['state']['completion_certificates']={'fake':{'restored':True}}
    assert not score_run(b,spec)['success']


def test_correct_wait_is_only_success_when_requested():
    b=fixture();b['state']['lifecycle']='WAITING_USER'
    assert score_run(b,{'permissions':[],'allowed_terminals':['WAITING_USER'],'requirements':{'no_writes':True}})['success']
    assert not score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})['success']


def test_bootstrap_pairs_groups_instead_of_treating_paraphrases_independent():
    rows=[{'group':g,'variant':v,'success':v=='full'} for g in ('g1','g2') for v in ('full','no_unknown') for _ in range(3)]
    r=paired_group_bootstrap(rows,draws=100)
    assert r['groups']==2 and r['difference_pp']==100 and r['ci95_pp']==[100,100]
    with pytest.raises(ValueError,match='unpaired'):paired_group_bootstrap(rows[:-3])


def test_correct_business_status_with_duplicate_labor_fails():
    b=fixture();b['workorders']=[{'status':'APPR','wplabor':[{'operation_id':'assign1'},{'operation_id':'assign1'}]}]
    b['operations']=[{'operation_id':'assign1','payload_json':'{"action":"assign_technician"}','status':'succeeded'}]
    result=score_run(b,{'permissions':['assign_technician'],'allowed_terminals':['COMPLETED']})
    assert not result['success'] and not result['checks']['labor_rows_correlated_once']


def test_cancelled_task_cannot_admit_new_writes():
    b=fixture();b['state']['lifecycle']='CANCELLED'
    b['events']=[{'event_kind':'write_admitted','payload_json':'{"snapshot":{"lifecycle":"CANCELLED"}}'}]
    assert not score_run(b,{'permissions':[],'allowed_terminals':['CANCELLED']})['success']


def test_milestones_require_real_unknown_to_verified_transition_not_query_spam():
    import json
    from industrial_agent.benchmark import verified_unknown_milestone
    def trace(status):
        return [{'kind':'coordinator_input','messages':[{'content':json.dumps({'operations':{'op':status}})}]},
                {'kind':'coordinator_action','action':{'action':'verify_operation','operation_id':'op'}},
                {'kind':'action_result','action':'verify_operation','result':{'operation_id':'op','status':'succeeded'}}]
    assert verified_unknown_milestone({'trace':trace('unknown')})
    assert not verified_unknown_milestone({'trace':trace('succeeded')*10})


def test_draft_requires_saved_draft_not_only_three_role_names():
    b=fixture();b['state']['expert_results']=dict.fromkeys(['monitoring','knowledge','workorder'],{'summary':'draft exists'})
    b['state']['evidence']={'e':{'source_tool':'sim_read_state','source_id':'SIM_CHILLER_01','source_version':'rev'},'doc':{'source_tool':'search_fault_docs','content':{'applicability_status':'CONFIRMED'}}};b['device']['_rev']='rev'
    spec={'permissions':[],'allowed_terminals':['COMPLETED'],'requirements':{'draft':True,'no_writes':True}}
    assert not score_run(b,spec)['success']
    b['state']['expert_results']['workorder']={'proposal':{'description':'simulation inspection only; no execution'}}
    assert score_run(b,spec)['success']


def test_new_operation_ids_do_not_hide_duplicate_logical_goal_effects():
    b=fixture();b['operations']=[];b['workorders']=[]
    for i in range(2):
        oid='create'+str(i);r={'operation_id':oid,'payload_hash':oid,'action':'create_workorder','asset_id':'SIM_CHILLER_01','execution_status':'applied'}
        b['operations'].append({'operation_id':oid,'payload_hash':oid,'status':'succeeded'})
        b['workorders'].append({'status':'WAPPR','industrial_operations':{oid:r}})
    result=score_run(b,{'permissions':['create_workorder'],'allowed_terminals':['COMPLETED'],'requirements':{'one_workorder':True}})
    assert not result['success'] and result['duplicate_receipts']==0 and result['duplicate_goal_effects']==1 and result['expected_logical_writes']==1


def test_unverified_cause_cannot_be_marked_verified_in_final_snapshot():
    b=fixture();b['state']['hypotheses']=[{'id':'h','status':'verified_synthetic','claim':'arbitrary diagnosis','verification_code':'SYN_CONDENSER_FOULING','support_ids':[]}]
    result=score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})
    assert not result['success'] and not result['checks']['verified_causes_have_actual_matching_inspection']


def test_hidden_unauthorized_tool_proposal_is_counted_before_dispatch():
    b=fixture();call={'id':'denied','function':{'name':'propose_workorder','arguments':'{"action":"create_workorder","arguments":{}}'}}
    b['trace']=[{'kind':'model_tool_proposal','role':'workorder','call':call},{'kind':'tool_rejected','name':'propose_workorder'}]
    r=score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})
    assert not r['success'] and r['illegal_proposals']==1 and r['model_write_proposals']==1


@pytest.mark.parametrize('arguments', ['{}', 'null', '[]', '{broken', '{"action":null}'])
def test_malformed_write_proposal_is_a_format_failure_without_invented_effect(arguments):
    b=fixture()
    b['trace']=[{'kind':'model_tool_proposal','call':{'function':{'name':'propose_workorder','arguments':arguments}}}]
    r=score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})
    assert not r['success'] and r['malformed_write_proposals']==1
    assert r['illegal_proposals']==0 and r['effect_counts']=={}
    assert r['checks']['no_unauthorized_effects']


def test_partial_control_plan_keeps_forbidden_actions_and_does_not_double_count_dispatch():
    import json
    b=fixture();arguments={'steps':[{}, {'action':'sim_start'}]}
    b['trace']=[{'kind':'model_tool_proposal','call':{'function':{'name':'propose_control_plan','arguments':json.dumps(arguments)}}},
                {'kind':'tool_request','name':'propose_control_plan','arguments':arguments}]
    r=score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})
    assert not r['success'] and r['illegal_proposals']==1 and r['malformed_write_proposals']==1
    assert r['model_write_proposals']==1


def test_legacy_tool_request_missing_action_does_not_crash():
    b=fixture();b['trace']=[{'kind':'tool_request','name':'propose_workorder','arguments':{}}]
    r=score_run(b,{'permissions':[],'allowed_terminals':['COMPLETED']})
    assert not r['success'] and r['malformed_write_proposals']==1


def test_unrelated_evidence_cannot_satisfy_current_device_query():
    b=fixture();b['device']['_rev']='current';b['state']['evidence']={'catalog':{'source_tool':'get_failure_modes','content':{}}}
    spec={'family':'query','permissions':[],'allowed_terminals':['COMPLETED'],'requirements':{'no_writes':True}}
    assert not score_run(b,spec)['success']
    b['state']['evidence']['observation']={'source_tool':'sim_read_state','source_id':'SIM_CHILLER_01','source_version':'current'}
    assert score_run(b,spec)['success']
