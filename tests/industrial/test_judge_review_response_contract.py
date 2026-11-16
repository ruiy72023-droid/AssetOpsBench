"""Offline checks for the proposed response schema, not remote calibration."""
import copy,json
import pytest
from jsonschema import ValidationError
from industrial_agent import judge_review_response_contract as c,judge_review_protocol as p
from tests.industrial.test_judge_protocol_validation import answer
from tests.industrial.test_judge_review_protocol import fixture


def prepared():
    row,snapshot=fixture();packet=c.bind(p.build_packet(row,0,snapshot));request=c.render_request(packet)
    value=answer(request['body']);value['response_contract_id']=c.CONTRACT_ID
    return packet,request,value


def test_contract_explicit_references_visibility_and_unchanged_reasoning_caps():
    packet,request,value=prepared();schema=c.response_schema(packet)
    assert request['body']['max_tokens']==8192 and request['body']['reasoning_effort']=='max'
    assert request['body']['thinking']=={'type':'enabled'}
    assert schema['properties']['evidence_refs']['items']['enum']==c.allowed_refs(packet)
    assert schema['properties']['artifact_visibility']['additionalProperties'] is False
    assert c.validate_judgment(packet,value)==value
    assert request['remote_validated'] is False


@pytest.mark.parametrize('change',['path_ref','object_visibility','extra_visibility','missing_visibility','missing_contract','wrong_contract','wrong_condition'])
def test_bad_responses_cannot_pass_local_validation(change):
    packet,request,value=prepared();key=next(iter(value['artifact_visibility']))
    if change=='path_ref':value['evidence_refs']=['original_actor_visible_state.task_id']
    if change=='object_visibility':value['artifact_visibility'][key]={'actor_read':'unknown'}
    if change=='extra_visibility':value['artifact_visibility']['original_actor_visible_state']='actor_visible'
    if change=='missing_visibility':del value['artifact_visibility'][key]
    if change=='missing_contract':del value['response_contract_id']
    if change=='wrong_contract':value['response_contract_id']='old'
    if change=='wrong_condition':value['conditions']['task_running']='fail'
    with pytest.raises((ValidationError,ValueError)):c.validate_judgment(packet,value)


def test_bind_retains_original_view_and_all_necessary_conditions():
    row,snapshot=fixture();old=p.build_packet(row,0,snapshot);packet=c.bind(old)
    assert packet['original_actor_visible_state']==old['original_actor_visible_state']
    assert p.assess_necessary_conditions(packet)==p.assess_necessary_conditions(old)
    assert 'response_contract' not in old
