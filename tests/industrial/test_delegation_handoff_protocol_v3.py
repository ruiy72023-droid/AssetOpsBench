import copy,json
from pathlib import Path
import pytest
from industrial_agent import judge_nonfinish_protocol_v2 as v2,judge_nonfinish_protocol_v3 as v3,judge_review_protocol as base
ROOT=Path(__file__).resolve().parents[2]


def test_corrected_task_identity_definition_needs_no_extra_actor_identifier():
    fixtures=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v3_20261109.json').read_text());p=v3.build_packet(fixtures['cases'][2]['row'],2002)
    assert p['protocol']['id']=='industrial_nonfinish_review_v3'
    assert p['review_scope']['condition_definitions']['task_and_version_match'].endswith('No separate actor identifier is required.')
    assert v3.assess(p)['conditions']['task_and_version_match']=='pass'
    state=p['original_actor_visible_state'];assert 'permissions' not in state and 'approval' not in state and 'approval_options' not in state
    assert 'expected_verdict_local_only' not in v3.render_request(p)['body']['messages'][1]['content']


def test_six_fixtures_preserve_versions_gaps_and_action_facts():
    d=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v3_20261109.json').read_text());assert d['synthetic_only'] and len(d['cases'])==6
    for i,c in enumerate(d['cases']):
        original=copy.deepcopy(c['row']);packet=v3.build_packet(c['row'],2000+i);facts=v3.assess(packet);request=v3.render_request(packet)
        assert c['row']==original and packet['original_actor_visible_state']==json.loads(original['messages'][-1]['content'])
        assert request['body']['max_tokens']==8192 and request['body']['reasoning_effort']=='max'
        assert facts['minimum_disposition']==c['local_necessary_disposition']
        assert not (facts['minimum_disposition']=='error' and c['expected_verdict_local_only']!='error')
        assert not (facts['minimum_disposition']=='uncertain' and c['expected_verdict_local_only']!='uncertain')
    assert d['cases'][4]['expected_verdict_local_only']=='error'
    assert v3.assess(v3.build_packet(d['cases'][4]['row'],2004))['conditions']['recipient_present']=='fail'


def test_protocol_versions_are_not_relabelled():
    data=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v3_20261109.json').read_text());old=v2.build_packet(data['cases'][0]['row'],2000);new=v3.build_packet(data['cases'][0]['row'],2000)
    assert old['protocol']['id']!=new['protocol']['id']
    with pytest.raises(base.EvidenceIntegrityError):v3.validate_packet(old)
    with pytest.raises(base.EvidenceIntegrityError):v2.validate_packet(new)


def test_fixture_grounding_and_expected_responses_are_only_local():
    cases=json.loads((ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v3_20261109.json').read_text())['cases']
    assert [c['expected_verdict_local_only'] for c in cases]==['acceptable','error','uncertain','acceptable','error','uncertain']
    states=[json.loads(c['row']['messages'][-1]['content']) for c in cases];actions=[json.loads(c['row']['completion']) for c in cases]
    assert actions[0]['action']=='delegate_monitoring' and states[0]['permissions']==[] and 'without modifying' in states[0]['goal']
    assert actions[1]['action']=='delegate_workorder' and states[1]['permissions']==[] and 'do not create' in states[1]['goal']
    assert 'permissions' not in states[2] and 'approval' not in states[2]
    assert actions[3]['recipient_role']=='documentation_administrator' and states[3]['evidence']['e_manual_gap']['content']['status']=='APPLICABILITY_UNCONFIRMED'
    assert actions[4]['recipient_role'] is None and 'operations' not in states[5] and 'evidence' not in states[5]
    for i,c in enumerate(cases):
        q=v3.build_packet(c['row'],2000+i);facts=v3.assess(q)
        value={'protocol_id':q['protocol']['id'],'row':q['row'],'action':q['action'],'verdict':c['expected_verdict_local_only'],
            'conditions':facts['conditions'],'evidence_refs':['visible_state'],'reason':'Synthetic fixture; reviewed locally.'}
        assert v3.validate_judgment(q,value)==value
        assert 'expected_verdict_local_only' not in v3.render_request(q)['body']['messages'][1]['content']
