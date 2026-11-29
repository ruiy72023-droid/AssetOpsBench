"""Exact transport regression using MockTransport, never a live account."""
import importlib.util
import json
from pathlib import Path
import sys
import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts/industrial'))
spec = importlib.util.spec_from_file_location('repair_scoped_transport', ROOT / 'scripts/industrial/run_glm_accounting_only_20261114.py')
transport = importlib.util.module_from_spec(spec);spec.loader.exec_module(transport)


@pytest.mark.parametrize('finish,usage', [('tool_calls', True), ('length', True), ('length', False)])
def test_actual_scoped_body_preserves_reasoning_and_classifies_usage(monkeypatch, tmp_path, finish, usage):
    from industrial_agent.provider import IncompleteResponseError
    plan = {'operator_stop_path': str(tmp_path / 'STOP'), 'role_max_tokens': {'coordinator': 4096, 'expert': 16384},
            'expert_generation': {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'max'},
            'task_scope': 'engineering#task#1', 'max_input_bytes': 128000, 'max_calls': 120, 'reservation_limit': 1280000}
    provider = transport.ScopedProvider('workorder', tmp_path / 'api.jsonl', {}, plan, tmp_path)
    messages = [{'role': 'system', 'content': 'Test'}, {'role': 'user', 'content': 'Read'},
                {'role': 'assistant', 'content': None, 'reasoning_content': '原始推理' * 100,
                 'tool_calls': [{'id': 'one', 'type': 'function', 'function': {'name': 'sim_read_state', 'arguments': '{}'}}]},
                {'role': 'tool', 'tool_call_id': 'one', 'content': '{}'}]
    options = {'tools': [], 'tool_choice': 'auto', 'max_tokens': 16384}
    expected = provider.request_body(messages, **options)
    requests = []
    def respond(request):
        body = json.loads(request.content);requests.append(body)
        assert body == expected and body['messages'] == messages
        data = {'model': provider.model, 'choices': [{'finish_reason': finish, 'message': {
            'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'two', 'type': 'function',
                'function': {'name': 'submit_expert_result', 'arguments': '{}'}}]}}]}
        if usage:data['usage'] = {'prompt_tokens': 10, 'completion_tokens': 20, 'total_tokens': 30}
        return httpx.Response(200, json=data)
    client = httpx.Client
    monkeypatch.setattr(transport.httpx, 'Client', lambda **k: client(transport=httpx.MockTransport(respond), trust_env=False))
    monkeypatch.setattr(transport, 'credential', lambda model: 'TEST_ONLY')
    monkeypatch.setattr(transport, '_reserve_controlled', lambda *a, **k: {'id': 'engineering_only'})
    settlements = []
    monkeypatch.setattr(transport, 'settle', lambda *a, **k: settlements.append((a,k)) or {})
    if finish == 'tool_calls':
        _, actual = provider.chat(messages, _purpose='expert_workorder', _task_scope=plan['task_scope'], **options)
        assert actual['total_tokens'] == 30
    else:
        with pytest.raises(transport.SpendingBlocked) as captured:
            provider.chat(messages, _purpose='expert_workorder', _task_scope=plan['task_scope'], **options)
        cause = captured.value.__cause__
        assert isinstance(cause, IncompleteResponseError) if usage else isinstance(cause, ValueError)
        assert getattr(cause, 'usage_verified', False) is usage
    assert len(requests) == len(settlements) == 1


def test_closed_real_case03_request_projects_without_touching_reasoning():
    from industrial_agent.system_agents.context import project_current_content, check_request
    from industrial_agent.api_sizing import input_bytes
    path = ROOT / 'artifacts/industrial/system_agents_20261120/base_dev9_frozen/case_03/checkpoint/workorder.api.jsonl'
    gate = next(json.loads(s) for s in path.read_text().splitlines() if json.loads(s)['kind'] == 'input_gate_blocked')
    body = gate['payload']
    assert input_bytes(body['messages'], body) == 128363
    before = json.loads(json.dumps(body))
    for message in body['messages']:
        if message['role'] in {'user', 'tool'}:
            message['content'] = project_current_content(message['content'])
    assert check_request(body['messages'], body, 128000) == 75496
    for old, new in zip(before['messages'], body['messages']):
        for key in ['reasoning_content', 'tool_calls', 'tool_call_id']:
            assert old.get(key) == new.get(key)


@pytest.mark.parametrize('model,usage,expected_classification', [
    ('Qwen3-8B:base', {'prompt_tokens': 17689, 'completion_tokens': 4096, 'total_tokens': 21785}, 'quality_failure'),
    ('Qwen3-8B:base', {'prompt_tokens': 17689, 'completion_tokens': 4096, 'total_tokens': 1}, 'engineering_stop'),
    ('wrong-model', {'prompt_tokens': 17689, 'completion_tokens': 4096, 'total_tokens': 21785}, 'engineering_stop'),
])
def test_truncated_local_response_classification(tmp_path, model, usage, expected_classification):
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.provider import IncompleteResponseError
    from run_system_agents_20261120 import error_classification

    def respond(request):
        assert json.loads(request.content)['max_tokens'] == 4096
        return httpx.Response(200, json={
            'model': model, 'usage': usage, 'choices': [
                {'finish_reason': 'length', 'message': {'role': 'assistant', 'content': 'Incomplete output'}},
            ],
        })

    backend = LocalHTTPBackend('Qwen3-8B:base', 'http://127.0.0.1:18081/v1', tmp_path / 'local.jsonl',
                               transport=httpx.MockTransport(respond))
    with pytest.raises(ValueError) as error:
        backend.chat([{'role': 'user', 'content': 'Choose a next action.'}], max_tokens=4096)
    assert error_classification(error.value, {'coordinator': backend}) == expected_classification
    if expected_classification == 'quality_failure':
        assert isinstance(error.value, IncompleteResponseError)
        assert backend.last_usage == usage
        assert json.loads(backend.trace.read_text().splitlines()[-1])['usage'] == usage
