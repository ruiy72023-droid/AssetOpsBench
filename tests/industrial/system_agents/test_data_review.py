"""Prevent evaluation/script traces and private fixtures entering new data."""
import importlib.util
import json
from pathlib import Path
import pytest
from industrial_agent.system_agents.data import export_accepted, sha

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location('system_review_tests', ROOT / 'scripts/industrial/review_system_episodes_20261120.py')
REVIEW = importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(REVIEW)
SFT_SPEC = importlib.util.spec_from_file_location('system_sft_tests', ROOT / 'scripts/industrial/prepare_system_sft_20261120.py')
SFT = importlib.util.module_from_spec(SFT_SPEC);SFT_SPEC.loader.exec_module(SFT)
EXEC_SPEC = importlib.util.spec_from_file_location('system_review_execution_tests', ROOT / 'scripts/industrial/run_system_reviews_20261120.py')
EXEC = importlib.util.module_from_spec(EXEC_SPEC);EXEC_SPEC.loader.exec_module(EXEC)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.mark.parametrize('field', ['scenario', 'recovery_profile', 'normal_primary', 'expected_recovery_private'])
def test_private_fixture_nested_fields_never_go_to_judge(field):
    with pytest.raises(ValueError, match='private fixture'):
        REVIEW.public_only({'timeline': [{'result': {field: {'answer': 1}}}]})
    REVIEW.public_only({'result': {'inspection_result': {'finding': 'actual observed fouling'}}})


@pytest.mark.parametrize('split,model', [('dev', 'glm-5.3'), ('test', 'glm-5.3'), ('train', 'SCRIPTED_TEST_ONLY')])
def test_whole_episode_export_refuses_evaluation_or_scripted_data(tmp_path, split, model):
    operation = tmp_path / 'operation';case = operation / 'case_01'
    put(case / 'plan.json', {'run_id': 'unit_episode', 'public': {'task_id': 'unit'}, 'private': {'split': split}})
    put(operation / 'manifest.json', {'coordinator': 'teacher', 'cases': [{'path': str(case)}]})
    put(case / 'result.json', {'success': True})
    audit = case / 'system_agent_audit.jsonl'
    audit.write_text(json.dumps({'id': 'unit_call', 'kind': 'model_request', 'request': {'role': 'coordinator', 'model': model}}) + '\n' +
                     json.dumps({'kind': 'model_response', 'call_id': 'unit_call', 'response': {'tool_calls': []}}) + '\n')
    review = tmp_path / 'review.json'
    put(review, {'operation_manifest_sha256': sha(operation / 'manifest.json'), 'reviewer_independent': True,
                 'episodes': [{'run_id': 'unit_episode', 'accepted': True, 'whole_episode_reviewed': True,
                               'result_sha256': sha(case / 'result.json'), 'audit_sha256': sha(audit)}]})
    output = tmp_path / 'must_not_publish'
    with pytest.raises(ValueError):
        export_accepted(operation, review, output)
    assert not output.exists()


def test_review_requires_quiescent_closed_operation(tmp_path):
    with pytest.raises(ValueError, match='wait for this operation to close'):
        REVIEW.prepare(tmp_path, tmp_path / 'review')
    assert not (tmp_path / 'review').exists()


def native_rows():
    return [{'split': split, 'task_id': 'unit_' + split, 'episode_id': 'episode_' + split,
             'condition_group': 'condition_' + split, 'enable_thinking': True,
             'tools': [{'type': 'function', 'function': {'name': 'finish', 'parameters': {
                 'type': 'object', 'properties': {}, 'additionalProperties': False}}}],
             'assistant': {'tool_calls': [{'function': {'name': 'finish', 'arguments': '{}'}}]}}
            for split in ['train', 'validation']]


def test_native_data_refuses_condition_leakage_and_invalid_tool_labels():
    rows = native_rows()
    assert SFT.validate_rows(rows)['episodes'] == 2
    rows[1]['condition_group'] = rows[0]['condition_group']
    with pytest.raises(ValueError, match='crosses training/validation'):
        SFT.validate_rows(rows)
    rows = native_rows()
    rows[0]['assistant']['tool_calls'][0]['function']['name'] = 'invented_action'
    with pytest.raises(ValueError, match='invalid tool label'):
        SFT.validate_rows(rows)
    rows = native_rows()
    rows[0]['assistant']['tool_calls'].append(rows[0]['assistant']['tool_calls'][0])
    with pytest.raises(ValueError, match='exactly one'):
        SFT.validate_rows(rows)


def review_source(path):
    request = REVIEW.body(-1, {'public_task': {'goal': 'Read telemetry only', 'permissions': []}})
    case = {'case_id': 'unit_calibration', 'rows': [-1], 'body': request,
            'body_sha256': EXEC.value_sha(request),
            'input_bytes': EXEC.input_bytes(request['messages'], request), 'expected_calibration': 'acceptable'}
    source = {'cases': [case], 'episodes': [], 'source_files': {}, 'egress_authorized': False,
              'requests_sent': 0, 'model': 'deepseek-flash', 'endpoint': EXEC.ENDPOINT,
              'operation_manifest_sha256': '0' * 64}
    put(path, source)
    return source


def test_separate_review_grant_blocks_all_transport(tmp_path, monkeypatch):
    source, out = tmp_path / 'source.json', tmp_path / 'review'
    review_source(source)
    EXEC.prepare(source, out)
    assert not json.loads((out / 'pending_grant.json').read_text())['user_authorized']
    def forbidden(*args, **kwargs):
        pytest.fail('no credential access or external request before actual separate grant')
    monkeypatch.setattr(EXEC, 'credential', forbidden)
    monkeypatch.setattr(EXEC, 'post', forbidden)
    with pytest.raises(FileNotFoundError):
        EXEC.execute(out)
    with pytest.raises(ValueError, match='actual reply'):
        EXEC.authorize(out, '')
    assert not (out / 'execution_started.json').exists()


def test_review_body_mutation_refused_before_package(tmp_path):
    source, out = tmp_path / 'source.json', tmp_path / 'review'
    data = review_source(source)
    data['cases'][0]['body']['messages'][-1]['content'] += ' changed'
    put(source, data)
    with pytest.raises(ValueError, match='sizing or body'):
        EXEC.prepare(source, out)
    assert not out.exists()
