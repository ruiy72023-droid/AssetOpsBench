import json
import pytest
from industrial_agent import judge_approval_focus_v1 as v1,judge_approval_focus_v2 as v2,judge_nonfinish_protocol_v4 as proto

def answer(packet,verdict):
 return {'content':json.dumps({'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':proto.assess(packet)['conditions'],'evidence_refs':['visible_state'],'reason':'Fixture.'})}

@pytest.mark.parametrize('idx,expected',[(0,'acceptable'),(1,'error'),(2,'error'),(3,'uncertain')])
def test_binding_and_missing_evidence(idx,expected):
 packet,_,_,_,eid=v1.synthetic_fixture(idx);body,n=v2.body_for(packet,[eid] if idx==3 else []);assert v2.validate(packet,body,answer(packet,expected))['verdict']==expected;assert 'actor_visible_state.approved_plan' in body['messages'][0]['content'];assert 'candidate_matches_option' in body['messages'][0]['content']

def test_real_full_state_remains_under_cap():
 packet=json.load(open('artifacts/industrial/oversized_context_20261109/row_1200/packet.json'));body,n=v2.body_for(packet);p=json.loads(body['messages'][1]['content']);assert n<=64000 and p['actor_visible_state']==packet['original_actor_visible_state'] and p['unexpanded_evidence_ids']==[]
