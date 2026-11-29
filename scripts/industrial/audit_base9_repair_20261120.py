"""Read-only verification of the closed failures; no execute or model transport."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from collections import Counter

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'artifacts/industrial/system_agents_20261120/base_dev9_frozen'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(output):
    result = {'closed_operation': 'system_415c7060753c43b1', 'read_only': True,
              'old_execute_reopened': False, 'files': {}, 'cases': []}
    # Hash every retained source, including original responses and receipts.
    for path in sorted(BASE.rglob('*')):
        if path.is_file():result['files'][str(path)] = sha(path)
    for name in ['summary.json','checkpoint.json','STOP_REQUESTED.json','OPERATION_CLOSED.json']:
        assert (BASE / name).is_file()
    summary = json.loads((BASE / 'summary.json').read_text())
    closed = json.loads((BASE / 'OPERATION_CLOSED.json').read_text())
    assert closed['automatic_resume'] is False and closed['summary_sha256'] == sha(BASE / 'summary.json')
    assert summary['n'] == 3 and summary['unstarted_count'] == 6 and not summary['full_split_measured']
    for index in range(1, 4):
        case = BASE / f'case_{index:02d}'
        raw = json.loads((case / 'raw.json').read_text())
        audit = [json.loads(s) for s in (case / 'system_agent_audit.jsonl').read_text().splitlines()]
        state = raw['state']; run = Path('/opt/industrial-runtime/runs') / raw['run_id']
        with sqlite3.connect('file:' + str(run / 'state.sqlite') + '?mode=ro', uri=True) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            operations = [tuple(r) for r in db.execute('SELECT operation_id,status,payload_hash FROM operations ORDER BY operation_id')]
        expected = sorted((o['operation_id'],o['status'],o['payload_hash']) for o in raw['operations'])
        assert operations == expected
        assert state['budget']['unknown_usage_calls'] == 0
        inputs = Counter(json.dumps(e['current'], sort_keys=True, ensure_ascii=False) for e in audit if e['kind'] == 'coordinator_decision_input')
        row = {'task_id': summary['records'][index-1]['task_id'], 'run_id': raw['run_id'],
               'classification': summary['records'][index-1]['classification'],
               'error': json.loads((case / 'error.json').read_text()),
               'program_success': json.loads((case / 'result.json').read_text())['success'],
               'coordinator_inputs': sum(inputs.values()), 'distinct_inputs': len(inputs),
               'largest_identical_input_count': max(inputs.values()),
               'observations': len(raw['device']['observations']), 'unknown_usage_calls': 0,
               'applied_actions': dict(Counter(r['action'] for r in raw['device'].get('industrial_operations',{}).values() if r.get('execution_status') == 'applied')),
               'live_operation_rows_match_raw': True,
               'checkpoint_manifest_sha256': sha(case / 'checkpoint/manifest.json')}
        gate = []
        for line in (run / 'workorder.api.jsonl').read_text().splitlines():
            entry = json.loads(line)
            if entry['kind'] == 'input_gate_blocked':
                gate.append({k:v for k,v in entry.items() if k != 'payload'})
        row['input_gates'] = gate
        result['cases'].append(row)
    third = result['cases'][2]['input_gates'][-1]
    assert third['input_bytes'] == 128363 and third['request_sent'] is False and third['reservation_created'] is False
    for name in ['teacher_canary_frozen','teacher_collection_frozen']:
        directory = BASE.parent / name
        assert not (directory / 'started.json').exists()
        result[name] = {'started': False, 'manifest_sha256': sha(directory / 'manifest.json'),
                        'grant_sha256': sha(directory / 'current_operation_grant.json')}
    output = Path(output)
    if output.exists():
        assert json.loads(output.read_text()) == result, 'closed evidence changed since verification'
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return {k:v for k,v in result.items() if k != 'files'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser();parser.add_argument('--output', required=True)
    print(json.dumps(verify(parser.parse_args().output), ensure_ascii=False, indent=2))
