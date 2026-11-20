"""Parse Qwen's native tool envelope without repairing names or arguments."""
import hashlib
import json
import re


def parse_tool_message(message):
    result = dict(message)
    content = result.get('content') or ''
    if '<tool_call>' not in content:
        return result
    blocks = re.findall(r'<tool_call>\s*(.*?)\s*</tool_call>', content, re.S)
    if len(blocks) != content.count('<tool_call>') or content.count('</tool_call>') != len(blocks):
        raise ValueError('incomplete native tool envelope')
    calls = []
    for index, block in enumerate(blocks):
        value = json.loads(block)
        if set(value) != {'name', 'arguments'} or not isinstance(value['name'], str) or not isinstance(value['arguments'], dict):
            raise ValueError('invalid native tool object')
        calls.append({'id': 'call_' + hashlib.sha256((str(index) + block).encode()).hexdigest()[:24],
                      'type': 'function', 'function': {'name': value['name'],
                      'arguments': json.dumps(value['arguments'], ensure_ascii=False)}})
    result['content'] = re.sub(r'<tool_call>.*?</tool_call>', '', content, flags=re.S).strip() or None
    result['tool_calls'] = calls
    return result
