import copy,json
import pytest
from industrial_agent import judge_approval_focus_v1 as f,judge_nonfinish_protocol_v4 as p

def answer(packet,verdict,refs=None):
 return {'content':json.dumps({'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':p.assess(packet)['conditions'],'evidence_refs':refs or ['visible_state'],'reason':'Synthetic local review.'})}

@pytest.mark.parametrize('idx,verdict',[(0,'acceptable'),(1,'error'),(2,'error'),(3,'uncertain')])
def test_positive_negative_stale_and_unexpanded(idx,verdict):
 packet,body,n,expected,eid=f.synthetic_fixture(idx);assert expected==verdict;assert f.validate(packet,body,answer(packet,verdict))['verdict']==verdict

def test_unexpanded_dependency_cannot_be_accepted_or_cited():
 packet,body,_,_,eid=f.synthetic_fixture(3)
 with pytest.raises(ValueError,match='material evidence unavailable'):f.validate(packet,body,answer(packet,'acceptable'))
 with pytest.raises(ValueError,match='unexpanded evidence cited'):f.validate(packet,body,answer(packet,'uncertain',['visible_state',eid]))

def test_original_state_and_action_not_changed():
 packet,body,_,_,_=f.synthetic_fixture(0);v=json.loads(body['messages'][1]['content']);v['actor_visible_state']['permissions']=[];body['messages'][1]['content']=json.dumps(v)
 with pytest.raises(ValueError,match='projection/source mismatch'):f.validate(packet,body,answer(packet,'acceptable'))

def test_real_packet_fits_all_evidence_is_expanded():
 packet=json.load(open('artifacts/industrial/oversized_context_20261109/row_1200/packet.json'));body,n=f.body_for(packet);v=json.loads(body['messages'][1]['content']);assert n<=64000 and v['unexpanded_evidence_ids']==[] and v['actor_visible_state']==packet['original_actor_visible_state'] and len(v['actor_visible_state']['evidence'])==26
