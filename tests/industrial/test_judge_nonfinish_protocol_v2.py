import copy,json
import pytest
from industrial_agent import judge_nonfinish_protocol_v2 as v2,judge_nonfinish_protocol as v1,judge_review_protocol as base
from tests.industrial.test_judge_nonfinish_protocol import fixture,mutate


def test_empty_present_counts_map_is_zero_and_model_is_told_explicitly():
    r=fixture('verify_operation');mutate(r,'state',lambda s:s['operations'].update(op1='unknown'));old=v1.build_packet(r,3);p=v2.build_packet(r,3)
    assert v1.assess(old)['conditions']==v2.assess(p)['conditions']
    assert v2.assess(p)['conditions']['verification_query_available']=='pass'
    request=v2.render_request(p);assert 'prior count is exactly zero' in request['body']['messages'][0]['content']
    assert 'uses zero for a missing operation key' in p['review_scope']['condition_definitions']['verification_query_available']
    assert p['protocol']['id']=='industrial_nonfinish_review_v2' and old['protocol']['id']=='industrial_nonfinish_review_v1'


def test_absent_map_is_unknown_and_limit_boundary_fails():
    r=fixture('verify_operation');mutate(r,'state',lambda s:s['operations'].update(op1='unknown'));mutate(r,'state',lambda s:s.pop('verification_query_counts'))
    assert v2.assess(v2.build_packet(r,3))['conditions']['verification_query_available']=='unknown'
    mutate(r,'state',lambda s:s.update(verification_query_counts={'op1':2}));assert v2.assess(v2.build_packet(r,3))['conditions']['verification_query_available']=='fail'


def test_both_versions_preserve_original_state_and_reject_cross_protocol_packet():
    r=fixture('request_approval');before=copy.deepcopy(r);old=v1.build_packet(r,3);new=v2.build_packet(r,3)
    assert old['original_actor_visible_state']==new['original_actor_visible_state'] and r==before
    with pytest.raises(base.EvidenceIntegrityError):v2.validate_packet(old)
    with pytest.raises(base.EvidenceIntegrityError):v1.validate_packet(new)
