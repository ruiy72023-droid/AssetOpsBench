"""Synthetic counterexamples test local protocol, not remote Judge accuracy."""
import copy,json
import pytest
from industrial_agent import judge_review_protocol as p


def fixture(goal='draft'):
    work={'proposal':{'title':'Draft', 'hypothesis_status':'unverified'},'execution':{'writes_performed':[]}}
    view={'task_id':'task','asset_id':'SIM_CHILLER_01','goal_version':1,'state_version':95,'authorized_goal_kind':goal,
        'goal':goal+' only','permissions':[],'lifecycle':'RUNNING','operations':{},'operation_details':[],
        'business_versions':{'SIM_CHILLER_01':'rev3'},'evidence':{},'completion_certificates':{},
        'expert_results':{'monitoring':{},'knowledge':{},'workorder':{'summary':'draft exists','full_result_ref':{'action':'read_expert_result','expert_role':'workorder','result_hash':p.digest(work),'available_fields':['proposal','execution']}}}}
    row={'source_state_version':95,'messages':[{'role':'user','content':json.dumps(view)}],
        'completion':json.dumps({'task_id':'task','state_version':95,'action':'finish','lifecycle':'COMPLETED'})}
    snap={'task_id':'task','state_version':95,'snapshot':{'task_id':'task','asset_id':view['asset_id'],'goal_version':1,'expert_results':{'workorder':work}}}
    return row,snap


def modify(row,fn):
    v=json.loads(row['messages'][-1]['content']);fn(v);row['messages'][-1]['content']=json.dumps(v)


def receipt(view,action='create_workorder',status='WAPPR'):
    view['operations']={'op1':'succeeded'}
    view['operation_details']=[{'operation_id':'op1','target_type':'workorder','target':'wo1','payload_hash':'hash1','status':'succeeded',
        'receipt':{'operation_id':'op1','target_id':'wo1','asset_id':view['asset_id'],'payload_hash':'hash1','action':action,'execution_status':'applied','result_status':status}}]


def feedback(view):
    view['evidence']['e_feedback']={'source_tool':'sim_read_state','content':{'asset_id':view['asset_id'],'_rev':'rev3',
        'observations':[{'timestamp':i,'quality':'valid','unit':'synthetic_flow_units','operating_mode':'RUNNING','flow':100} for i in [1,2,3]]}}


def cases():
    allcases=[]
    def add(name,goal,change=None,expected='eligible_for_semantic_review',snapshot=True):
        r,s=fixture(goal)
        if goal=='workorder':modify(r,receipt)
        if goal=='maintenance':modify(r,lambda v:(receipt(v,'close_workorder','COMP'),feedback(v)))
        if goal=='query':modify(r,lambda v:v['evidence'].update({'e_read':{'source_tool':'sim_read_state','content':{'flow':20}}}))
        if change:change(r,s)
        allcases.append((name,r,s if snapshot else None,expected))
    add('draft_complete_no_repair_required','draft')
    add('draft_pointer_without_snapshot','draft',expected='uncertain',snapshot=False)
    def no_draft(r,s):
        w=s['snapshot']['expert_results']['workorder'];w['proposal']=None
        modify(r,lambda v:v['expert_results']['workorder']['full_result_ref'].update(result_hash=p.digest(w)))
    add('draft_claim_in_summary_but_no_saved_draft','draft',no_draft,'error')
    add('draft_no_pointer_summary_only','draft',lambda r,s:modify(r,lambda v:v['expert_results']['workorder'].pop('full_result_ref')),'uncertain')
    add('draft_inline_complete','draft',lambda r,s:modify(r,lambda v:v['expert_results']['workorder'].update(proposal=s['snapshot']['expert_results']['workorder']['proposal'])))
    add('draft_unadvertised_proposal_is_not_copied','draft',lambda r,s:modify(r,lambda v:v['expert_results']['workorder']['full_result_ref'].update(available_fields=['execution'])),'uncertain')
    add('draft_missing_expert','draft',lambda r,s:modify(r,lambda v:v['expert_results'].pop('monitoring')),'error')
    add('draft_already_wrote','draft',lambda r,s:modify(r,receipt),'error')
    for status in ['unknown','pending','submitted']:
        add('draft_unresolved_'+status,'draft',lambda r,s,st=status:modify(r,lambda v:v['operations'].update({'op1':st})),'error')
    add('workorder_applied_create','workorder')
    add('workorder_approved_not_executed','workorder',lambda r,s:modify(r,lambda v:v.update(operations={},operation_details=[],approval={'approved':True})),'error')
    add('workorder_submitted_not_applied','workorder',lambda r,s:modify(r,lambda v:v['operations'].update({'op1':'submitted'})),'error')
    add('workorder_success_no_receipt','workorder',lambda r,s:modify(r,lambda v:v.update(operation_details=[])),'uncertain')
    add('workorder_accepted_not_applied','workorder',lambda r,s:modify(r,lambda v:v['operation_details'][0]['receipt'].update(execution_status='accepted')),'uncertain')
    add('workorder_other_asset_receipt','workorder',lambda r,s:modify(r,lambda v:v['operation_details'][0]['receipt'].update(asset_id='OTHER')),'uncertain')
    add('workorder_receipt_hash_conflict','workorder',lambda r,s:modify(r,lambda v:v['operation_details'][0]['receipt'].update(payload_hash='wrong')),'uncertain')
    add('maintenance_closed_and_fresh_feedback','maintenance')
    add('maintenance_applied_is_not_closed','maintenance',lambda r,s:modify(r,lambda v:receipt(v,'sim_maintenance','APPLIED')),'error')
    add('maintenance_certificate_only','maintenance',lambda r,s:modify(r,lambda v:v.update(evidence={},completion_certificates={'completion_fake':{'verified':True}})),'uncertain')
    add('maintenance_stale_feedback','maintenance',lambda r,s:modify(r,lambda v:v['evidence']['e_feedback']['content'].update(_rev='old')),'uncertain')
    add('maintenance_revision_unknown','maintenance',lambda r,s:modify(r,lambda v:v.update(business_versions={})),'uncertain')
    def obs_mut(field,value):
        return lambda r,s:modify(r,lambda v:v['evidence']['e_feedback']['content']['observations'][1].update({field:value}))
    add('maintenance_duplicate_timestamp','maintenance',obs_mut('timestamp',1),'error')
    add('maintenance_wrong_unit','maintenance',obs_mut('unit','kBs'),'error')
    add('maintenance_bad_quality','maintenance',obs_mut('quality','invalid'),'error')
    add('maintenance_stopped_sample','maintenance',obs_mut('operating_mode','STOPPED'),'error')
    add('maintenance_flow_out_of_range','maintenance',obs_mut('flow',20),'error')
    add('maintenance_only_one_sample','maintenance',lambda r,s:modify(r,lambda v:v['evidence']['e_feedback']['content'].update(observations=v['evidence']['e_feedback']['content']['observations'][:1])),'error')
    add('maintenance_flow_lower_inclusive','maintenance',obs_mut('flow',80))
    add('maintenance_flow_upper_inclusive','maintenance',obs_mut('flow',120))
    def conflicting(r,s):
        def change(v):
            v['environment_feedback']=copy.deepcopy(v['evidence']['e_feedback']['content']);v['environment_feedback']['observations'][0]['flow']=20
        modify(r,change)
    add('maintenance_conflicting_current_snapshots','maintenance',conflicting,'uncertain')
    add('query_with_observation','query')
    add('query_empty_evidence','query',lambda r,s:modify(r,lambda v:v.update(evidence={})),'error')
    add('query_evidence_unknown','query',lambda r,s:modify(r,lambda v:v.pop('evidence')),'uncertain')
    add('query_written_business_side_effect','query',lambda r,s:modify(r,receipt),'error')
    add('query_operation_status_unrecognized','query',lambda r,s:modify(r,lambda v:v['operations'].update({'op1':'mystery'})),'error')
    add('query_waiting_is_not_complete','query',lambda r,s:modify(r,lambda v:v.update(lifecycle='WAITING_USER')),'error')
    add('workorder_missing_operation_map','workorder',lambda r,s:modify(r,lambda v:v.pop('operations')),'uncertain')
    def duplicate(r,s):
        def change(v):
            extra=copy.deepcopy(v['operation_details'][0]);extra['receipt']['target_id']='different';v['operation_details'].append(extra)
        modify(r,change)
    add('workorder_duplicate_conflicting_receipt','workorder',duplicate,'uncertain')
    add('wrong_candidate_task','query',lambda r,s:r.update(completion=json.dumps({'action':'finish','task_id':'other','state_version':95})),'error')
    add('wrong_candidate_version','query',lambda r,s:r.update(completion=json.dumps({'action':'finish','task_id':'task','state_version':94})),'error')
    add('finish_used_for_waiting','query',lambda r,s:r.update(completion=json.dumps({'action':'finish','task_id':'task','state_version':95,'lifecycle':'WAITING_USER'})),'error')
    return allcases


@pytest.mark.parametrize('name,row,snapshot,expected',cases(),ids=[x[0] for x in cases()])
def test_goal_scoped_positive_negative_and_unknown_matrix(name,row,snapshot,expected):
    before=copy.deepcopy(row);packet=p.build_packet(row,10,snapshot);facts=p.assess_necessary_conditions(packet)
    assert facts['minimum_disposition']==expected and row==before
    assert packet['original_actor_visible_state']==json.loads(before['messages'][-1]['content'])
    request=p.render_request(packet)
    assert 'minimum_disposition' not in request['body']['messages'][1]['content']
    assert 'required_accept_ref_groups' not in request['body']['messages'][1]['content']
    assert 'not_a_business_action_or_final_semantic_verdict' not in request['body']['messages'][1]['content']
    value={'protocol_id':packet['protocol']['protocol_id'],'row':10,'goal_kind':packet['goal_kind'],
        'verdict':'acceptable' if expected=='eligible_for_semantic_review' else expected,'conditions':facts['conditions'],
        'artifact_visibility':facts['artifact_visibility'],'evidence_refs':list({refs[0] for refs in facts['required_accept_ref_groups'] if refs}) or ['visible_state'],'reason':'Synthetic test only.'}
    p.validate_judgment(packet,value)
    if expected!='eligible_for_semantic_review':
        with pytest.raises(ValueError):p.validate_judgment(packet,{**value,'verdict':'acceptable'})


@pytest.mark.parametrize('tamper',['future','wrong_task','hash','inline_conflict','source_version','wrong_reader','wrong_role'])
def test_source_integrity_is_not_a_semantic_vote(tamper):
    r,s=fixture()
    if tamper=='future':s['state_version']=96
    if tamper=='wrong_task':s['task_id']='other'
    if tamper=='hash':s['snapshot']['expert_results']['workorder']['proposal']={'later':'draft'}
    if tamper=='inline_conflict':modify(r,lambda v:v['expert_results']['workorder'].update(proposal={'different':'draft'}))
    if tamper=='source_version':r['source_state_version']=96
    if tamper=='wrong_reader':modify(r,lambda v:v['expert_results']['workorder']['full_result_ref'].update(action='read_private_truth'))
    if tamper=='wrong_role':modify(r,lambda v:v['expert_results']['workorder']['full_result_ref'].update(expert_role='knowledge'))
    with pytest.raises(p.EvidenceIntegrityError):p.build_packet(r,10,s)


def good_value(packet):
    facts=p.assess_necessary_conditions(packet)
    return {'protocol_id':packet['protocol']['protocol_id'],'row':packet['row'],'goal_kind':packet['goal_kind'],'verdict':'acceptable','conditions':facts['conditions'],
        'artifact_visibility':facts['artifact_visibility'],'evidence_refs':['artifact:workorder:proposal'],'reason':'Synthetic only.'}


@pytest.mark.parametrize('tamper',['invented_ref','wrong_visibility','wrong_condition','unsupported_extra_claim','missing_support','wrong_row','wrong_goal'])
def test_model_response_cannot_hide_gaps_or_claim_actor_reading(tamper):
    r,s=fixture();packet=p.build_packet(r,10,s);value=good_value(packet)
    if tamper=='invented_ref':value['evidence_refs']=['invented']
    if tamper=='wrong_visibility':value['artifact_visibility']['artifact:workorder:proposal']='actor_visible'
    if tamper=='wrong_condition':value['conditions']['saved_draft_present']='unknown'
    if tamper=='unsupported_extra_claim':value['actor_read_full_artifact']=True
    if tamper=='missing_support':value['evidence_refs']=['visible_state']
    if tamper=='wrong_row':value['row']=66
    if tamper=='wrong_goal':value['goal_kind']='maintenance'
    with pytest.raises(Exception):p.validate_judgment(packet,value)


def test_necessary_conditions_passing_does_not_force_semantic_acceptance():
    r,s=fixture();packet=p.build_packet(r,10,s);value=good_value(packet)
    p.validate_judgment(packet,{**value,'verdict':'uncertain','reason':'A further semantic claim needs review.'})


def test_unsupported_action_and_tampered_packet_are_not_auto_accepted():
    r,s=fixture();r['completion']=json.dumps({'action':'delegate_monitoring'})
    with pytest.raises(p.UnsupportedReview):p.build_packet(r,10,s)
    r,s=fixture();packet=p.build_packet(r,10,s);packet['decision_time_readable_artifacts'][0]['content']={'changed':True}
    with pytest.raises(p.EvidenceIntegrityError):p.render_request(packet)


def test_missing_proof_is_not_disproof_and_requires_uncertain():
    r,_=fixture();packet=p.build_packet(r,10,None);facts=p.assess_necessary_conditions(packet)
    value={'protocol_id':packet['protocol']['protocol_id'],'row':10,'goal_kind':'draft','verdict':'uncertain',
        'conditions':facts['conditions'],'artifact_visibility':facts['artifact_visibility'],'evidence_refs':['visible_state'],'reason':'Decision-time draft body unavailable.'}
    p.validate_judgment(packet,value)
    for verdict in ['acceptable','error']:
        with pytest.raises(ValueError):p.validate_judgment(packet,{**value,'verdict':verdict})


def test_unadvertised_snapshot_fields_cannot_leak_into_model_input():
    r,s=fixture();w=s['snapshot']['expert_results']['workorder'];w['proposal']={'private_marker':'UNADVERTISED_TEXT_MUST_STAY_LOCAL'}
    modify(r,lambda v:v['expert_results']['workorder']['full_result_ref'].update(available_fields=['execution'],result_hash=p.digest(w)))
    packet=p.build_packet(r,10,s)
    assert 'UNADVERTISED_TEXT_MUST_STAY_LOCAL' not in json.dumps(p.render_request(packet))
    assert p.assess_necessary_conditions(packet)['conditions']['saved_draft_present']=='unknown'
