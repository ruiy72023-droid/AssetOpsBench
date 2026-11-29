"""Agent-facing contracts built on the upstream work-order response envelope."""
from __future__ import annotations

import json
from servers.wo.envelope import envelope, error
from industrial_agent.state.store import digest


class ToolContractError(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def tool_failure(exc):
    code = getattr(exc, 'code', 'PERMISSION_DENIED' if isinstance(exc, PermissionError) else 'INVALID_TOOL_ARGUMENT')
    return {**error(str(exc), code), 'accepted': False, 'details': getattr(exc, 'details', {})}


def tool_success(value):
    return envelope(value)


def original_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def segment(value, *, offset=0, max_bytes=8192, expected_record_hash=None):
    """Lossless JSON text ranges; offsets count Unicode characters, sizes UTF-8 bytes."""
    text = original_json(value)
    identity = digest(value)
    if expected_record_hash is not None and identity != expected_record_hash:
        from industrial_agent.state.store import Conflict
        raise Conflict('segmented record changed from the supplied version')
    if type(offset) is not int or not 0 <= offset <= len(text) or type(max_bytes) is not int or not 4 <= max_bytes <= 8192:
        raise ToolContractError('INVALID_RECORD_RANGE', 'Use a valid character offset and 4..8192 UTF-8 bytes.')
    end, size = offset, 0
    while end < len(text):
        width = len(text[end].encode('utf-8'))
        if size + width > max_bytes:
            break
        size += width
        end += 1
    return {'record_hash': identity, 'encoding': 'canonical_json_utf8', 'offset_unit': 'unicode_characters',
            'offset': offset, 'end_offset': end, 'next_offset': end if end < len(text) else None,
            'total_characters': len(text), 'total_utf8_bytes': len(text.encode('utf-8')),
            'complete': offset == 0 and end == len(text), 'text': text[offset:end]}
