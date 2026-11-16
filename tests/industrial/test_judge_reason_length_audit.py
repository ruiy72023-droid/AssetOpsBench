import copy
import pytest
from industrial_agent import judge_reason_length_audit as audit
from tests.industrial.test_judge_review_response_contract import prepared


def test_414_character_reason_is_only_a_proposed_audit_not_acceptance():
    packet,request,value=prepared();value['reason']='x'*414;original=copy.deepcopy(value)
    result=audit.audit(packet,value)
    assert not result['strict_v3_valid'] and result['extended_shape_and_other_checks_valid']
    assert not result['sample_accepted'] and not result['production_protocol_changed'] and value==original


@pytest.mark.parametrize('change',['length','bad_ref','bad_condition','bad_visibility'])
def test_extended_audit_does_not_waive_other_rules(change):
    packet,request,value=prepared();value['reason']='x'*414
    if change=='length':value['reason']='x'*801
    if change=='bad_ref':value['evidence_refs']=['invented']
    if change=='bad_condition':value['conditions']['task_running']='fail'
    if change=='bad_visibility':value['artifact_visibility']={}
    assert not audit.audit(packet,value)['extended_shape_and_other_checks_valid']
