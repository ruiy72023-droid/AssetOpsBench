import copy,json
import pytest
from industrial_agent import judge_delegate_format_v3 as v3, judge_delegate_focused_v1 as focus, judge_nonfinish_protocol_v4 as proto

def message(packet,verdict,refs=None):
    return {'content':json.dumps({'protocol_id':packet['protocol']['id'],'row':packet['row'],'action':packet['action'],'verdict':verdict,'conditions':proto.assess(packet)['conditions'],'evidence_refs':refs or ['visible_state'],'reason':'Synthetic offline check.'})}

def fixture(i):
    packet,_,_,material,expected,eid=focus.synthetic_fixture(i)
    unexpanded=[eid] if i==3 else []
    body,_=v3.render(packet,unexpanded)
    return packet,body,material,expected,eid

@pytest.mark.parametrize('i',[0,1,2,3])
def test_original_calibrated_fixture_conditions_and_projection(i):
    p,b,m,verdict,e=fixture(i);refs=['visible_state',e] if i==0 else ['visible_state']
    assert v3.validate(p,b,message(p,verdict,refs),m)['verdict']==verdict

def test_real_response_is_still_invalid_and_hypothetical_copy_is_not_acceptance():
    from pathlib import Path
    p=json.loads(Path('artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109/replacement_sample_pending/packet.json').read_text());material=focus.material_evidence(p);s=p['original_actor_visible_state'];hidden=[e for e,v in s['evidence'].items() if v.get('source_tool') in focus.DOCS and e not in material];body,_=v3.render(p,hidden)
    response=json.loads(next(Path('artifacts/industrial/candidate_v2_row873_review_20261109/campaign').glob('*_response.json')).read_text())['data']['choices'][0]['message']
    with pytest.raises(Exception):v3.validate(p,body,response,material)
    obj=json.loads(response['content']);del obj['type'];synthetic={'content':json.dumps(obj)}
    assert v3.validate(p,body,synthetic,material)['verdict']=='acceptable' # offline sensitivity only; original remains invalid

@pytest.mark.parametrize('mutation',['extra','conflict','missing','bad_condition','bad_reference','hidden_reference','type_nested'])
def test_invalid_outputs_rejected(mutation):
    p,b,m,_,e=fixture(0);v=json.loads(message(p,'acceptable',['visible_state',e])['content'])
    if mutation=='extra':v['type']='json_object'
    elif mutation=='conflict':v['override_verdict']='error'
    elif mutation=='missing':del v['reason']
    elif mutation=='bad_condition':v['conditions']['task_running']='fail'
    elif mutation=='bad_reference':v['evidence_refs'].append('e_invented')
    elif mutation=='type_nested':v['conditions']['type']='object'
    elif mutation=='hidden_reference':
        p,b,m,_,e=fixture(3);v=json.loads(message(p,'acceptable',['visible_state',e])['content'])
    with pytest.raises(Exception):v3.validate(p,b,{'content':json.dumps(v)},m)

def test_cannot_claim_acceptance_when_material_not_expanded():
    p,b,m,_,e=fixture(3)
    with pytest.raises(Exception):v3.validate(p,b,message(p,'acceptable',['visible_state']),m)

def test_request_only_changes_system_format_text():
    p,old,oldn,_,_,_=focus.synthetic_fixture(0);new,n=v3.render(p,[])
    assert new['messages'][0]['content']==old['messages'][0]['content']+v3.CLARIFICATION
    assert new['messages'][1:]==old['messages'][1:]
    assert {k:v for k,v in new.items() if k!='messages'}=={k:v for k,v in old.items() if k!='messages'}
    assert n>oldn
