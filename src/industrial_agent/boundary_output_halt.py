"""Verify known, fully settled GLM output failures without releasing usage."""
import hashlib
import json
from pathlib import Path


def verify(db, cfg, proof):
    try:
        files = proof['files']
        for name, digest in files.items():
            if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
                return False
        rid = proof['reservation_id']
        journal = Path(cfg['receipt_directory'])
        raw_path = proof['response_path']
        reserved_path = str(journal / (rid + '_reserved.json'))
        settled_path = str(journal / (rid + '_settled.json'))
        if not {raw_path, reserved_path, settled_path}.issubset(files):
            return False
        reserved = json.loads(Path(reserved_path).read_text())
        settled = json.loads(Path(settled_path).read_text())
        raw = json.loads(Path(raw_path).read_text())
        data = raw['data']; choice = data['choices'][0]; usage = data['usage']
        total = usage['prompt_tokens'] + usage['completion_tokens']
        row = db.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?', (rid,)).fetchone()
        empty_length = (raw['role'] == 'coordinator' and data['model'] == 'glm-5.3'
            and reserved['max_output_tokens'] in (512,2048,4096)
            and reserved['max_output_tokens'] == usage['completion_tokens']
            and choice['finish_reason'] == 'length'
            and not choice['message'].get('content') and not choice['message'].get('tool_calls')
            and settled['halt_reason'] == 'IncompleteResponseError')
        malformed_tool = False
        if (raw['role'] == 'workorder' and data['model'] == 'glm-5.3-flash'
                and ((reserved['max_output_tokens'] in (2048,4096)
                      and reserved['max_output_tokens'] == usage['completion_tokens'])
                     or (proof.get('failure_kind')=='known_malformed_arguments_8192_v1'
                         and reserved['max_output_tokens']==8192
                         and type(usage['completion_tokens']) is int
                         and 0<usage['completion_tokens']<=8192))
                and choice['finish_reason'] == 'tool_calls' and settled['halt_reason'] == 'JSONDecodeError'):
            for tool in choice['message'].get('tool_calls', []):
                arguments = tool['function']['arguments']
                if not isinstance(arguments, str):
                    return False
                try:
                    json.loads(arguments)
                except json.JSONDecodeError:
                    malformed_tool = True
        return bool((empty_length or malformed_tool)
            and reserved['purpose'] == 'bounded_boundary_budget_pilot'
            and reserved['reservation_id'] == settled['reservation_id'] == rid
            and reserved['batch'] == settled['batch'] == cfg['batch_id']
            and usage['total_tokens'] == total and settled['reported_tokens'] == total
            and settled['http_status'] == 200
            and row == (cfg['batch_id'], reserved['reserved_tokens'], total, 'http_200'))
    except (KeyError, TypeError, ValueError, OSError, IndexError):
        return False
