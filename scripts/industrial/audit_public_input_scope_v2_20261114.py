"""Keep legacy private-field checks, with a source-backed public lineage exception.

Only root state.control_plan_lineage[*].event may be exempted. Nothing is removed
from actor inputs or exported examples. The historical auditor stays unchanged.
"""
import copy
import json
import sqlite3
from audit_teacher_data import hidden_paths
from industrial_agent.state.store import digest

LINEAGE_KEYS = {'plan_hash', 'previous_plan_hash', 'event', 'record_sha256',
                'approval_id', 'approval_revoked_at_record',
                'completed_step_count', 'operation_ids'}
PUBLIC_EVENTS = {'before_replacement', 'proposed', 'approved', 'step_applied', 'step_verified'}


def lineage_records(checkpoint):
    records = {}
    with sqlite3.connect('file:' + str(checkpoint / 'state.sqlite') + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        if 'control_plan_history' not in tables:
            return records
        for row in db.execute('select * from control_plan_history where task_id=? order by rowid', ('task',)):
            record = json.loads(row['record_json'])
            grant, progress = record.get('approval') or {}, record.get('progress') or {}
            entry = {'plan_hash': row['plan_hash'], 'previous_plan_hash': row['previous_plan_hash'],
                     'event': row['kind'], 'record_sha256': digest(record), 'approval_id': grant.get('id'),
                     'approval_revoked_at_record': grant.get('revoked'),
                     'completed_step_count': progress.get('index', 0),
                     'operation_ids': [op['operation_id'] for op in record['operations']]}
            records[digest(entry)] = {'entry': entry, 'state_version': record['state_version']}
    return records


def public_input_issues(messages, *, records, state_version):
    audited = copy.deepcopy(messages)
    for message in audited:
        try:
            state = json.loads(message['content'])
        except (ValueError, TypeError):
            continue
        if not isinstance(state, dict) or 'control_plan_lineage' not in state:
            continue
        lineage = state['control_plan_lineage']
        if not isinstance(lineage, list):
            return ['invalid_public_lineage_schema']
        for entry in lineage:
            if not isinstance(entry, dict) or set(entry) != LINEAGE_KEYS:
                return ['invalid_public_lineage_schema']
            if entry['event'] not in PUBLIC_EVENTS:
                return ['invalid_public_lineage_event']
            backed = records.get(digest(entry))
            if not backed or backed['entry'] != entry or backed['state_version'] > state_version:
                return ['unbacked_or_future_public_lineage']
            # Inspection copy only; the actual source and training bytes stay exact.
            del entry['event']
        message['content'] = json.dumps(state, ensure_ascii=False)
    return hidden_paths(audited)
