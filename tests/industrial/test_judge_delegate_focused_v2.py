import json,pytest
from industrial_agent import judge_delegate_focused_v2 as v2,judge_delegate_focused_v1 as v1,judge_nonfinish_protocol_v4 as p

def answer(packet,verdict):return {'content':json.dumps({'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':p.assess(packet)['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic.'})}

def test_missing_measurement_is_explicitly_decision_relevant():
 packet,body,n,material,expected,eid=v2.synthetic_fixture(3);payload=json.loads(body['messages'][1]['content']);assert 'flow' not in payload['actor_visible_state']['evidence'][eid] and payload['actor_visible_state']['evidence'][eid]['content_visibility']=='not_expanded';assert 'only if' in packet['candidate_action']['instruction'].lower() and eid in material;assert v1.validate(packet,body,answer(packet,'uncertain'),material)['verdict']=='uncertain'
 with pytest.raises(ValueError,match='material evidence unavailable'):v1.validate(packet,body,answer(packet,'acceptable'),material)

@pytest.mark.parametrize('i',[0,1,2])
def test_other_cases_unchanged(i):assert v2.synthetic_fixture(i)==v1.synthetic_fixture(i)
