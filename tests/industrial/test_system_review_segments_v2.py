import importlib.util
from pathlib import Path
import json
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('segmented_review_test', ROOT / 'scripts/industrial/prepare_system_review_segments_v2_20261120.py')
review = importlib.util.module_from_spec(spec);spec.loader.exec_module(review)


def test_source_partition_has_complete_unmodified_values():
    source = {'timeline': [{'at': 't1', 'result': {'sources': ['中文正文' * 20, 'exact quote']}},
                           {'at': 't2', 'result': [None, False, {}, [], 3.14]}]}
    parts = review.atoms(source, maximum=300)
    assert review.restore(parts) == source
    assert len({tuple(part['path']) for part in parts}) == len(parts)
    with pytest.raises(review.ReviewHeld, match='no text truncation'):
        review.atoms({'indivisible': 'A' * 301}, maximum=300)


def test_complete_actual_teacher_source_is_bounded_without_private_device_fields():
    case = ROOT / 'artifacts/industrial/system_agents_20261120/repair_v2/teacher_canary_frozen/case_01'
    if not (case / 'result.json').exists():pytest.skip('requires retained actual completed teacher source')
    plan = json.loads((case / 'plan.json').read_text())
    bodies, files, proof = review.episode(case, plan, 0)
    assert proof['restored_payload_equal'] and proof['all_original_values_covered_once']
    assert 1 < len(bodies) <= review.MAX_PAGES + 1
    assert all(review.size(body) <= 128000 for body in bodies)
    for body in bodies:
        content = body['messages'][-1]['content']
        value = json.loads(content.split('PUBLIC EPISODE RECORD\n', 1)[1])
        device = value['actual_public_context']['terminal_public_device']
        assert review.public_document(device) == device
        review.original.public_only(value)
    final = json.loads(bodies[-1]['messages'][-1]['content'].split('PUBLIC EPISODE RECORD\n', 1)[1])
    assert final['review_scope'] == 'whole_chain' and final['all_source_pages_required']
    assert final['all_accepted_report_events']
    assert all(Path(path).is_file() for path in files)


def test_context_uses_domain_public_reader_not_raw_device(monkeypatch, tmp_path):
    raw = {'state': {'evidence': {}, 'expert_results': {}}, 'operations': [], 'events': [],
           'device': {'asset_id': 'SIM_CHILLER_01', 'parameters': {}, 'hidden_fixture': 'NEVER_EGRESS'}, 'workorders': []}
    monkeypatch.setattr(review.original, 'read', lambda path: raw)
    result = review.context(tmp_path, {'public': {'goal': 'public'}}, {'simulation_contract': {}})
    assert result['terminal_public_device'] == {'asset_id': 'SIM_CHILLER_01', 'parameters': {}}
    assert 'NEVER_EGRESS' not in json.dumps(result)


def test_v3_delivery_rejection_and_exact_feedback_survive_public_projection():
    import hashlib
    content = '{ "success": false, "error_code": "SOURCE_NOT_DELIVERED", "details": {"read_references": [{"source_ref":"src_real"}]}}'
    audit = [
        {'kind':'model_content_delivered','at':'t1','model_request_id':'request1','recipient_role':'knowledge','delivery_kind':'catalog','source_version':'v1'},
        {'kind':'report_rejected','at':'t2','same_delegation_correction':True,'rejected_claims':[{'claim':'unsupported'}]},
        {'kind':'agent_tool_feedback','at':'t3','role':'knowledge','tool_call_id':'call1','content':content},
        {'kind':'agent_tool_feedback','at':'t4','role':'knowledge','tool_call_id':'call2','content':'Schema validation error: missing source_ref'},
        {'kind':'explicit_read_capacity_feedback','at':'t5','original_delivered':False,'reasoning_preserved':True,
         'original_messages':[{'role':'assistant','reasoning_content':'INTERNAL_REASONING_MUST_NOT_EGRESS'}],
         'effective_messages':[{'role':'tool','content':'{"success":false,"error_code":"RECORD_EXCEEDS_REQUEST_CAPACITY"}'}]}
    ]
    output = review.original.public_agent_timeline(audit,{})
    assert len(output)==5
    assert output[0]['delivery_kind']=='catalog'
    assert output[1]['same_delegation_correction']
    assert output[2]['decoded_content']==json.loads(content)
    assert output[2]['raw_content_sha256']==hashlib.sha256(content.encode()).hexdigest()
    assert output[3]['decoded_content']==audit[3]['content']
    assert output[4]['effective_tool_feedback'][0]['success'] is False
    assert 'INTERNAL_REASONING_MUST_NOT_EGRESS' not in json.dumps(output)
    assert review.restore(review.atoms(output,maximum=400))==output
