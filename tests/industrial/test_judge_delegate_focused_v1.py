import copy,json
import pytest
from industrial_agent import judge_delegate_focused_v1 as f,judge_nonfinish_protocol_v4 as p

def answer(packet,verdict,refs=None):return {'content':json.dumps({'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':p.assess(packet)['conditions'],'evidence_refs':refs or ['visible_state'],'reason':'Synthetic.'})}

@pytest.mark.parametrize('i,verdict',[(0,'acceptable'),(1,'error'),(2,'uncertain'),(3,'uncertain')])
def test_positive_unauthorized_unknown_and_unexpanded(i,verdict):
 packet,body,n,material,expected,eid=f.synthetic_fixture(i);assert expected==verdict and f.validate(packet,body,answer(packet,verdict),material)['verdict']==verdict

def test_missing_material_cannot_pass_or_be_cited():
 packet,body,n,material,expected,eid=f.synthetic_fixture(3)
 with pytest.raises(ValueError,match='material evidence unavailable'):f.validate(packet,body,answer(packet,'acceptable'),material)
 with pytest.raises(ValueError,match='unexpanded evidence cited'):f.validate(packet,body,answer(packet,'uncertain',['visible_state',eid]),material)

def test_three_projection_fidelity_and_isolation():
 for i in (803,984,1171):
  packet=json.load(open(f'artifacts/industrial/oversized_context_20261109/row_{i}/packet.json'));material=f.material_evidence(packet);state=packet['original_actor_visible_state'];hidden=[eid for eid,e in state['evidence'].items() if e.get('source_tool') in f.DOCS and eid not in material];body,n=f.render(packet,hidden);payload=json.loads(body['messages'][1]['content']);restored=copy.deepcopy(payload['actor_visible_state'])
  for eid in hidden:restored['evidence'][eid]=state['evidence'][eid]
  assert restored==state and not set(hidden)&material;assert (n<=64000)==(i==1171)
