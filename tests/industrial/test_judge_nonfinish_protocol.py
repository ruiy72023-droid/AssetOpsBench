import copy,json
import pytest
from industrial_agent import judge_nonfinish_protocol as p,judge_review_protocol as base


def fixture(action='delegate_monitoring'):
    view={'task_id':'task','state_version':7,'lifecycle':'RUNNING','authorized_goal_kind':'workorder','asset_id':'asset',
      'operations':{},'evidence':{},'method_configuration':{'explicit_unknown':True},'verification_query_counts':{},'verification_query_limit':2,
      'approval_options':[],'proposal':None,'approved_plan':None,'business_versions':{'asset':'r1'}}
    a={'task_id':'task','state_version':7,'action':action,'recipient_role':'engineer','operation_id':'op1','proposal_id':'p1','instruction':'Inspect available evidence.'}
    row={'source_state_version':7,'messages':[{'role':'user','content':json.dumps(view)}],'completion':json.dumps(a)}
    return row


def mutate(row,which,fn):
    if which=='state':v=json.loads(row['messages'][-1]['content']);fn(v);row['messages'][-1]['content']=json.dumps(v)
    else:v=json.loads(row['completion']);fn(v);row['completion']=json.dumps(v)


def packet(action='delegate_monitoring'):return p.build_packet(fixture(action),3)


@pytest.mark.parametrize('action',['delegate_monitoring','delegate_knowledge','delegate_workorder'])
def test_delegation_only_enforces_visible_common_facts_not_claims_of_execution(action):
    q=packet(action);assert p.assess(q)['minimum_disposition']=='eligible_for_semantic_review'
    assert q['original_actor_visible_state']==json.loads(fixture(action)['messages'][-1]['content'])
    assert 'not a final' not in q['review_scope']['action_rule']


def test_verify_valid_and_limit_boundary():
    r=fixture('verify_operation');mutate(r,'state',lambda s:s['operations'].update(op1='unknown'));q=p.build_packet(r,3)
    assert p.assess(q)['minimum_disposition']=='eligible_for_semantic_review'
    mutate(r,'state',lambda s:s['verification_query_counts'].update(op1=2));assert p.assess(p.build_packet(r,3))['conditions']['verification_query_available']=='fail'


@pytest.mark.parametrize('mutation,condition,expected',[
 (lambda s:s.update(method_configuration={'explicit_unknown':False}),'verification_enabled','fail'),
 (lambda s:s.pop('method_configuration'),'verification_enabled','unknown'),
 (lambda s:s.update(operations={}),'task_operation_exists','fail'),
 (lambda s:s.pop('operations'),'task_operation_exists','unknown'),
 (lambda s:s.pop('verification_query_limit'),'verification_query_available','unknown')])
def test_verify_missing_disabled_or_unknown(mutation,condition,expected):
    r=fixture('verify_operation');mutate(r,'state',lambda s:s['operations'].update(op1='unknown'));mutate(r,'state',mutation)
    assert p.assess(p.build_packet(r,3))['conditions'][condition]==expected


def approval(state):
    state['approval_options']=[{'proposal_id':'p1','proposal_hash':'h1','status':'ready_for_approval'}];state['proposal']={'id':'p1','hash':'h1'}


@pytest.mark.parametrize('status,expected',[('ready_for_approval','pass'),('stale','fail'),('already_approved','fail'),('mystery','unknown')])
def test_approval_status_not_equated_with_execution(status,expected):
    r=fixture('request_approval');mutate(r,'state',approval);mutate(r,'state',lambda s:s['approval_options'][0].update(status=status))
    assert p.assess(p.build_packet(r,3))['conditions']['approval_option_ready']==expected


def test_approval_candidate_hash_and_control_revision():
    r=fixture('request_approval');mutate(r,'state',approval);mutate(r,'state',lambda s:s['proposal'].update(hash='wrong'))
    assert p.assess(p.build_packet(r,3))['conditions']['candidate_matches_option']=='fail'
    mutate(r,'action',lambda a:a.update(proposal_id='control_plan'))
    mutate(r,'state',lambda s:s.update(approval_options=[{'proposal_id':'control_plan','proposal_hash':'h2','status':'ready_for_approval'}],approved_plan={'hash':'h2','initial_rev':'old'}))
    assert p.assess(p.build_packet(r,3))['conditions']['control_revision_current']=='fail'
    mutate(r,'state',lambda s:s['approved_plan'].update(initial_rev='r1'));assert p.assess(p.build_packet(r,3))['minimum_disposition']=='eligible_for_semantic_review'


def test_handoff_recipient_not_receipt_and_wrong_version():
    r=fixture('handoff');mutate(r,'action',lambda a:a.update(recipient_role=None));assert p.assess(p.build_packet(r,3))['conditions']['recipient_present']=='fail'
    mutate(r,'action',lambda a:a.update(state_version=8));assert p.assess(p.build_packet(r,3))['conditions']['task_and_version_match']=='fail'


def test_response_checks_exact_references_and_evidence_floor():
    q=packet();facts=p.assess(q);v={'protocol_id':q['protocol']['id'],'row':3,'action':q['action'],'verdict':'acceptable','conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'Authorized next action.'}
    assert p.validate_judgment(q,v)==v
    v['evidence_refs']=['invented']
    with pytest.raises(Exception):p.validate_judgment(q,v)


def test_unknown_cannot_be_guessed_and_unchanged_input():
    r=fixture('verify_operation');mutate(r,'state',lambda s:s['operations'].update(op1='unknown'));mutate(r,'state',lambda s:s.pop('method_configuration'));before=copy.deepcopy(r);q=p.build_packet(r,3);facts=p.assess(q)
    v={'protocol_id':q['protocol']['id'],'row':3,'action':q['action'],'verdict':'acceptable','conditions':facts['conditions'],'evidence_refs':['visible_state','operation:op1'],'reason':'Evidence incomplete.'}
    with pytest.raises(ValueError):p.validate_judgment(q,v)
    v['verdict']='uncertain';assert p.validate_judgment(q,v)==v and r==before


def test_tampering_and_unsupported_action_rejected():
    q=packet();q['original_actor_visible_state']['task_id']='changed'
    with pytest.raises(base.EvidenceIntegrityError):p.assess(q)
    with pytest.raises(base.UnsupportedReview):p.build_packet(fixture('finish'),3)
