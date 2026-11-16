import copy,json
import pytest
from jsonschema import ValidationError
from industrial_agent import judge_reason_policy_v4 as v4
from tests.industrial.test_judge_review_response_contract import prepared


def test_bound_reason_and_wire_schema_800():
    packet,request,value=prepared();p=v4.bind(packet);r=v4.render_request(p)
    assert '"maxLength": 800' in r['body']['messages'][0]['content']
    assert '"maxLength": 400' not in r['body']['messages'][0]['content']
    assert r['body']['max_tokens']==8192 and r['body']['reasoning_effort']=='max'
    assert json.loads(r['body']['messages'][1]['content'])['reason_policy']['id']==v4.POLICY_ID
    for n in (400,414,800):
        v=copy.deepcopy(value);v['reason']='x'*n;original=copy.deepcopy(v)
        assert v4.validate_judgment(p,v)==original and v==original
    value['reason']='x'*801
    with pytest.raises(ValidationError):v4.validate_judgment(p,value)


@pytest.mark.parametrize('change',['bad_ref','bad_condition','bad_visibility','bad_id'])
def test_reason_extension_does_not_weaken_other_checks(change):
    packet,request,value=prepared();p=v4.bind(packet);value['reason']='x'*414
    if change=='bad_ref':value['evidence_refs']=['invented']
    if change=='bad_condition':value['conditions']['task_running']='fail'
    if change=='bad_visibility':value['artifact_visibility']={}
    if change=='bad_id':value['response_contract_id']='other'
    with pytest.raises((ValidationError,ValueError)):v4.validate_judgment(p,value)


def test_historical_original_is_not_rewritten_or_relabelled():
    packet,request,value=prepared();value['reason']='x'*414;before=copy.deepcopy(value)
    assert v4.validate_historical(packet,value)==before and value==before
    assert 'reason_policy' not in packet
