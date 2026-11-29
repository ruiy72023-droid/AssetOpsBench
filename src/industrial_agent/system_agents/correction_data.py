"""Replay original coordinator calls and supervise only runtime-accepted decisions."""
from __future__ import annotations

import json

from jsonschema import Draft202012Validator

from .data import encode_native_decision, normalize_reasoning


def _tool_call(call):
    function = call['function']
    arguments = json.loads(function['arguments'])
    if not isinstance(arguments, dict):
        raise ValueError('coordinator call arguments must be an object')
    return function['name'], arguments


def _rejection_context(following, call, tool_feedback, action_feedback):
    if not following:
        return None
    messages = following['request']['messages']
    if action_feedback is None:
        for previous, message in zip(messages, messages[1:]):
            if (message['role'] == 'tool' and message.get('tool_call_id') == call['id']
                    and previous['role'] == 'assistant'
                    and any(c['id'] == call['id'] and _tool_call(c) == _tool_call(call)
                            for c in previous.get('tool_calls', []))
                    and json.loads(message['content']) == tool_feedback['result']):
                return 'original_native_tool_exchange'
    else:
        for message in messages:
            if message['role'] != 'user':
                continue
            feedback = json.loads(message['content']).get('last_result') or {}
            if (feedback.get('result_ref') == {'kind': 'audit', 'identity': action_feedback['id']}
                    and feedback.get('status') == 'rejected'
                    and feedback.get('action') == action_feedback['action']
                    and feedback.get('arguments') == action_feedback['arguments']
                    and ('result' not in feedback or feedback['result'] == action_feedback['result'])):
                return 'original_runtime_feedback'
    raise ValueError('original next prompt does not contain matching rejection feedback')


def replay_turns(entries, *, program_success):
    """Bind each original coordinator response to its own rejection or dispatch events."""
    indices = [i for i, event in enumerate(entries) if event['kind'] == 'model_request'
               and event['request']['role'] == 'coordinator']
    if not indices:
        raise ValueError('no original coordinator requests')
    if len({entries[i]['id'] for i in indices}) != len(indices):
        raise ValueError('duplicate coordinator request identity')
    for index, (start, end) in enumerate(zip(indices, indices[1:] + [len(entries)])):
        request_event = entries[start]
        request = request_event['request']
        responses = [i for i in range(start + 1, end) if entries[i]['kind'] == 'model_response'
                     and entries[i]['call_id'] == request_event['id']]
        if len(responses) != 1 or request['model'].startswith('SCRIPTED'):
            raise ValueError('expected one original nonscripted response per coordinator request')
        response = entries[responses[0]]['response']
        call, = response['tool_calls']
        name, arguments = _tool_call(call)
        tools = {tool['function']['name']: tool['function']['parameters'] for tool in request['tools']}
        schema_valid = name in tools and Draft202012Validator(tools[name]).is_valid(arguments)
        outcomes = [e for e in entries[start + 1:end] if e['kind'] in (
            'coordinator_tool_feedback', 'coordinator_decision', 'action_feedback')]
        if any(e in outcomes for e in entries[start + 1:responses[0]]):
            raise ValueError('runtime outcome precedes original model response')
        tool_feedback = [e for e in outcomes if e['kind'] == 'coordinator_tool_feedback']
        decisions = [e for e in outcomes if e['kind'] == 'coordinator_decision']
        actions = [e for e in outcomes if e['kind'] == 'action_feedback']
        after = entries[end] if end < len(entries) else None
        rejection_context = None
        if tool_feedback:
            refusal, = tool_feedback
            if (decisions or (refusal['tool'], refusal['arguments']) != (name, arguments)
                    or refusal['result'].get('success') is not False):
                raise ValueError('tool rejection does not bind the original call')
            runtime_feedback = None
            if actions:
                runtime_feedback, = actions
                if (runtime_feedback['action'] != 'invalid' or runtime_feedback['status'] != 'rejected'
                        or outcomes != [refusal, runtime_feedback]):
                    raise ValueError('tool rejection has an unexpected dispatched action')
            outcome = 'tool_rejected'
            rejection_context = _rejection_context(after, call, refusal, runtime_feedback)
        else:
            decision, = decisions
            if (not schema_valid or (decision['decision']['action'], decision['decision']['arguments'])
                    != (name, arguments) or not actions or outcomes[:2] != [decision, actions[0]]
                    or (actions[0]['action'], actions[0]['arguments']) != (name, arguments)
                    or any(e['action'] != 'execute' for e in actions[1:])):
                raise ValueError('original call lacks a matching valid runtime decision and action receipt')
            if actions[0]['status'] == 'rejected':
                outcome = 'action_rejected'
                rejection_context = _rejection_context(after, call, None, actions[0])
            else:
                outcome = 'runtime_accepted'

        if program_success and outcome != 'runtime_accepted' and rejection_context is None:
            raise ValueError('program-passed episode ends with an uncorrected rejected call')
        assistant = {k: response[k] for k in ('content', 'tool_calls') if k in response}
        assistant['role'] = 'assistant'
        if response.get('reasoning_content'):
            assistant['reasoning_content'] = normalize_reasoning(response['reasoning_content'])
        row = {'messages': request['messages'], 'tools': request['tools'], 'assistant': assistant,
               'enable_thinking': True, 'decision_index': index, 'audit_call_id': request_event['id'],
               'native_tool_call_id': call['id'], 'tool': name, 'schema_valid': schema_valid,
               'runtime_outcome': outcome, 'outcome_audit_ids': [e['id'] for e in outcomes],
               'rejection_context': rejection_context,
               'context_request_audit_id': after['id'] if rejection_context else None}
        yield row


def encode_correction_turn(tokenizer, row):
    encoded = encode_native_decision(tokenizer, row)
    if row['runtime_outcome'] != 'runtime_accepted':
        encoded['loss_mask'] = [0] * len(encoded['input_ids'])
        encoded['supervised_tokens'] = 0
    return encoded
