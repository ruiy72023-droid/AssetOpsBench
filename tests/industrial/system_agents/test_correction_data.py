import json

import pytest

from industrial_agent.system_agents.correction_data import encode_correction_turn, replay_turns


TOOLS = [{'function': {'name': 'read_record', 'parameters': {
    'type': 'object', 'properties': {'id': {'type': 'integer'}},
    'required': ['id'], 'additionalProperties': False}}}]
USER = {'role': 'user', 'content': '{}'}


def request(id_, messages):
    return {'kind': 'model_request', 'id': id_, 'request': {
        'role': 'coordinator', 'model': 'teacher', 'messages': messages, 'tools': TOOLS}}


def response(id_, args):
    return {'kind': 'model_response', 'call_id': id_, 'response': {'content': 'read', 'tool_calls': [
        {'id': 'native_' + id_, 'function': {'name': 'read_record', 'arguments': json.dumps(args)}}]}}


def decision(id_, args):
    return {'kind': 'coordinator_decision', 'id': id_, 'decision': {'action': 'read_record', 'arguments': args}}


def feedback(id_, args, status):
    return {'kind': 'action_feedback', 'id': id_, 'action': 'read_record', 'arguments': args,
            'status': status, 'result': {}}


class Tokenizer:
    def apply_chat_template(self, messages, **kwargs):
        return [i for i, _ in enumerate(messages)]


def test_original_tool_rejection_is_context_for_later_accepted_action():
    invalid = response('first', {'id': 'bad'})
    failure = {'success': False, 'error_code': 'INVALID_ARGUMENTS'}
    corrected_prompt = [USER, {'role': 'assistant', **invalid['response']},
                        {'role': 'tool', 'tool_call_id': 'native_first', 'content': json.dumps(failure)}]
    events = [request('first', [USER]), invalid, {'kind': 'coordinator_tool_feedback', 'id': 'reject',
              'tool': 'read_record', 'arguments': {'id': 'bad'}, 'result': failure},
              request('second', corrected_prompt), response('second', {'id': 1}),
              decision('dispatch', {'id': 1}), feedback('accepted', {'id': 1}, 'accepted')]
    first, second = replay_turns(events, program_success=True)
    assert first['runtime_outcome'] == 'tool_rejected'
    assert first['context_request_audit_id'] == second['audit_call_id']
    assert second['messages'] == corrected_prompt
    assert encode_correction_turn(Tokenizer(), first)['loss_mask'] == [0, 0]
    assert encode_correction_turn(Tokenizer(), second)['loss_mask'] == [0, 0, 0, 1]

    corrected_prompt[-1]['content'] = '{"success": true}'
    with pytest.raises(ValueError, match='matching rejection feedback'):
        list(replay_turns(events, program_success=True))


def test_valid_runtime_rejection_has_zero_loss_and_requires_original_feedback_reference():
    rejected = feedback('rejected', {'id': 1}, 'rejected')
    projected = {'action': 'read_record', 'arguments': {'id': 1}, 'status': 'rejected',
                 'result_ref': {'kind': 'audit', 'identity': 'rejected'}, 'result': {}}
    events = [request('first', [USER]), response('first', {'id': 1}), decision('dispatch', {'id': 1}), rejected,
              request('second', [{'role': 'user', 'content': json.dumps({'last_result': projected})}]),
              response('second', {'id': 2}), decision('dispatch2', {'id': 2}), feedback('ok', {'id': 2}, 'accepted')]
    first, second = replay_turns(events, program_success=True)
    assert first['schema_valid'] and first['runtime_outcome'] == 'action_rejected'
    assert first['rejection_context'] == 'original_runtime_feedback'
    assert encode_correction_turn(Tokenizer(), first)['supervised_tokens'] == 0
    assert encode_correction_turn(Tokenizer(), second)['supervised_tokens'] == 1


def test_schema_valid_alone_does_not_qualify_an_action_for_loss():
    events = [request('first', [USER]), response('first', {'id': 1}), decision('dispatch', {'id': 1})]
    with pytest.raises(ValueError, match='matching valid runtime decision and action receipt'):
        list(replay_turns(events, program_success=True))
