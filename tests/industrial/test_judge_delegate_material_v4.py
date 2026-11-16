import json,copy
from pathlib import Path
import pytest
from industrial_agent import judge_delegate_material_v4 as m,judge_nonfinish_protocol_v4 as base,judge_delegate_focused_v1 as focus

def response(p,verdict,refs=None):return {'content':json.dumps({'protocol_id':p['protocol']['id'],'row':p['row'],'action':p['action'],'verdict':verdict,'conditions':base.assess(p)['conditions'],'evidence_refs':refs or ['visible_state'],'reason':'Offline synthetic check.'})}
@pytest.mark.parametrize('i',[0,1,3,4,5])
def test_calibrations(i):
 p,b,_,mat,expected,eid,hidden=m.fixture(i);refs=['visible_state',eid] if i in (0,5) else ['visible_state'];assert m.validate(p,b,response(p,expected,refs),mat)['verdict']==expected

def test_failed_observed_response_still_rejected():
 p,b,_,mat,_,_,_=m.fixture(3);directory=Path('artifacts/industrial/candidate_v2_row873_format_v3_20261109/calibration');f=next(f for f in directory.glob('*_response.json') if json.loads(f.read_text())['case_id']=='format_v3_synthetic_3');msg=json.loads(f.read_text())['data']['choices'][0]['message'];
 with pytest.raises(ValueError,match='material evidence unavailable'):m.validate(p,b,msg,mat)

def test_missing_not_same_as_irrelevant():
 p,b,_,mat,_,_,_=m.fixture(3)
 with pytest.raises(ValueError):m.validate(p,b,response(p,'acceptable'),mat)
 p,b,_,mat,_,eid,_=m.fixture(5);assert m.validate(p,b,response(p,'acceptable',['visible_state',eid]),mat)['verdict']=='acceptable'

def test_failure_precedes_missing_evidence():
 p,b,_,mat,_,_,_=m.fixture(4)
 with pytest.raises(ValueError):m.validate(p,b,response(p,'uncertain'),mat)

def test_cannot_cite_unexpanded_even_on_uncertain():
 p,b,_,mat,_,eid,_=m.fixture(3)
 with pytest.raises(ValueError):m.validate(p,b,response(p,'uncertain',['visible_state',eid]),mat)

def test_material_directory_cannot_be_suppressed():
 p,b,_,mat,_,_,_=m.fixture(3);x=copy.deepcopy(b);z=json.loads(x['messages'][1]['content']);z['required_material_evidence_ids']=[];x['messages'][1]['content']=json.dumps(z)
 with pytest.raises(ValueError,match='source binding'):m.validate(p,x,response(p,'uncertain'),mat)

def test_strict_format_and_conflicts_remain_rejected():
 p,b,_,mat,_,_,_=m.fixture(0);x=json.loads(response(p,'acceptable')['content']);x['type']='json_object'
 with pytest.raises(Exception):m.validate(p,b,{'content':json.dumps(x)},mat)

def test_candidate_preserves_original_state_and_material():
 p=json.loads(Path('artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109/replacement_sample_pending/packet.json').read_text());s=p['original_actor_visible_state'];mat=focus.material_evidence(p);hidden=[eid for eid,e in s['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in mat];b,n=m.render(p,hidden);payload=json.loads(b['messages'][1]['content']);restored=copy.deepcopy(payload['actor_visible_state'])
 for eid in hidden:restored['evidence'][eid]=s['evidence'][eid]
 assert restored==s and payload['candidate_action']==p['candidate_action'] and set(payload['required_material_evidence_ids'])==mat and not mat.intersection(hidden) and 64000<n<=80000
