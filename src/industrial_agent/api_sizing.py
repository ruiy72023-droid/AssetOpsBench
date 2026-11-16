"""One conservative full-request estimate for task and cross-process meters."""
import json


def input_bytes(messages, options):
    body = {k: v for k, v in options.items() if not k.startswith('_')}
    body['messages'] = messages
    return len(json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()) + 1024


def consistent_usage(usage):
    if not isinstance(usage, dict):
        return False
    if not all(type(usage.get(k)) is int and usage[k] >= 0
               for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')):
        return False
    if usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens']:
        return False
    details = usage.get('completion_tokens_details') or {}
    if not isinstance(details, dict):return False
    reasoning = details.get('reasoning_tokens', 0)
    return type(reasoning) is int and 0 <= reasoning <= usage['completion_tokens']
