import copy,json
import pytest
from industrial_agent import judge_row1072_protocol_v1 as p
from industrial_agent.state.store import digest

@pytest.fixture
def state():
 plan={'asset_id':'A','initial_rev':'r1','steps':[{'action':'sim_stop','arguments':{}},{'action':'sim_start','arguments':{}}],'version':1,'synthetic':True};plan['hash']=digest(plan)
 return {'asset_id':'A','goal_version':1,'approved_plan':plan,'plan_approval':{'plan_hash':plan['hash'],'goal_version':1,'revoked':False},'approval':{'revoked':True},'permissions':['sim_stop','sim_start'],'business_versions':{'A':'r1'},'plan_progress':{'index':0,'operations':[],'expected_rev':'r1'}}

def test_positive_distinct_revoked_workorder_approval(state):
 assert p.plan_facts(state)['minimum_disposition']=='eligible_for_semantic_review'

@pytest.mark.parametrize('change',['revoke','wrong_hash','wrong_rev','bad_progress','no_permission','tamper_plan'])
def test_known_violations(change,state):
 if change=='revoke':state['plan_approval']['revoked']=True
 if change=='wrong_hash':state['plan_approval']['plan_hash']='other'
 if change=='wrong_rev':state['business_versions']['A']='r2'
 if change=='bad_progress':state['plan_progress']['operations']=['op']
 if change=='no_permission':state['permissions']=['sim_start']
 if change=='tamper_plan':state['approved_plan']['steps'][0]['action']='sim_start'
 assert p.plan_facts(state)['minimum_disposition']=='error'

@pytest.mark.parametrize('field',['approved_plan','plan_approval','plan_progress','business_versions','permissions'])
def test_missing_evidence_is_unknown(field,state):
 del state[field];assert p.plan_facts(state)['minimum_disposition']=='uncertain'

def test_progress_uses_current_not_initial_revision(state):
 state['plan_progress']={'index':1,'operations':['op'],'expected_rev':'r2'};state['business_versions']['A']='r2';assert p.plan_facts(state)['minimum_disposition']=='eligible_for_semantic_review'
