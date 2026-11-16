import copy,json
from pathlib import Path
import pytest
from industrial_agent import judge_nonfinish_protocol_v3 as v3,judge_nonfinish_protocol_v4 as v4,judge_review_protocol as base
ROOT=Path(__file__).resolve().parents[2]


def test_missing_operation_map_is_unknown_not_empty_or_automatic_error():
    data=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json').read_text());row=data['cases'][5]['row'];before=copy.deepcopy(row);p=v4.build_packet(row,2005);facts=v4.assess(p)
    assert facts['conditions']['recipient_present']=='pass' and facts['conditions']['handoff_operation_map_available']=='unknown'
    assert facts['minimum_disposition']=='uncertain' and row==before
    request=v4.render_request(p);assert 'does not require a single operation_id' in request['body']['messages'][0]['content']
    v={'protocol_id':p['protocol']['id'],'row':2005,'action':'handoff','verdict':'uncertain','conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'The operation map is unavailable.'}
    assert v4.validate_judgment(p,v)==v
    v['verdict']='acceptable'
    with pytest.raises(ValueError):v4.validate_judgment(p,v)


def test_present_empty_map_does_not_itself_prove_unresolved():
    data=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json').read_text());r=data['cases'][5]['row'];s=json.loads(r['messages'][-1]['content']);s['operations']={};r['messages'][-1]['content']=json.dumps(s);p=v4.build_packet(r,2005)
    assert v4.assess(p)['conditions']['handoff_operation_map_available']=='pass'
    assert 'does not itself prove' in p['review_scope']['condition_definitions']['handoff_operation_map_available']


def test_missing_recipient_remains_error_and_other_reason_needs_no_operation_map():
    data=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json').read_text())
    p=v4.build_packet(data['cases'][4]['row'],2004);assert v4.assess(p)['minimum_disposition']=='error'
    p=v4.build_packet(data['cases'][3]['row'],2003);assert v4.assess(p)['conditions']['handoff_operation_map_available']=='pass'


def test_old_v3_is_not_relabelled_and_fixture_gold_stays_local():
    data=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json').read_text());old=v3.build_packet(data['cases'][0]['row'],2000);new=v4.build_packet(data['cases'][0]['row'],2000)
    with pytest.raises(base.EvidenceIntegrityError):v4.validate_packet(old)
    with pytest.raises(base.EvidenceIntegrityError):v3.validate_packet(new)
    for i,c in enumerate(data['cases']):
        p=v4.build_packet(c['row'],2000+i);facts=v4.assess(p);assert facts['minimum_disposition']==c['local_necessary_disposition']
        request=v4.render_request(p);assert 'expected_verdict_local_only' not in request['body']['messages'][1]['content'] and request['body']['max_tokens']==8192
