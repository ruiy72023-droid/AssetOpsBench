"""Read-only evidence audit after VS Code interruption; never calls a provider."""
import json
from pathlib import Path
import sqlite3
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parent))
import expansion_durable_entry_20261116 as entry
import run_expansion_campaign_20261116 as campaign
from audit_teacher_data import trace_samples
from audit_public_input_scope_v2_20261114 import lineage_records, public_input_issues
from industrial_agent.schemas import Action
from industrial_agent.runtime import parse_json
from industrial_agent.workorder_delegation import validate_delegation

RID = 'dcefa05bdc724d429a6e4e1a524021a3'

def audit():
    campaign.check()
    entry.verify_observer()
    root = campaign.OUT / 'batch_04'
    report = campaign.read(root / 'report.json')
    assert len(report['results']) == 5 and not report['not_executed']
    stop = [r for r in report['results'] if r['stop_reasons']]
    assert len(stop) == 1 and stop[0]['task_id'] == 'diversity_train_27'
    assert not stop[0]['score']['effect_counts'] and not stop[0]['score']['illegal_proposals']
    case = root / 'diversity_train_27'
    checkpoint = case / 'checkpoint'
    events = [json.loads(line) for line in (checkpoint / 'coordinator.api.jsonl').read_text().splitlines()]
    assert len(events) == 3 and events[0]['kind'] == 'request'
    error = events[1]
    assert error['kind'] == 'provider_http_error' and error['http_status'] == 429
    assert error['reservation_id'] == events[0]['reservation_id'] == RID
    assert error['diagnostic']['code'] == '1308' and not error['automatic_retry']
    cfg = campaign.read(case / 'pilot_control.json')
    files = {str(Path(__file__).resolve()): campaign.sha(__file__)}
    verified = []
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        unknown = dict(db.execute('SELECT r.id,r.actual,r.status,o.operation_id,o.usage_json FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE r.id=?', (RID,)).fetchone())
        assert unknown['actual'] is None and json.loads(unknown['usage_json']) is None
        assert unknown['status'] == 'http_429' and unknown['operation_id'] == campaign.OP_ID
        inflight = db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]
        assert inflight == 0
        accounting = [dict(r) for r in db.execute('SELECT r.id,r.actual,r.status,o.usage_json FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE o.operation_id=?', (campaign.OP_ID,))]
        assert [r['id'] for r in accounting if r['actual'] is None] == [RID]
        for result in report['results']:
            folder = root / result['task_id']
            assert campaign.read(folder / 'verdict.json') == result
            manifest = campaign.read(folder / 'checkpoint/manifest.json')
            for name, digest in manifest['files'].items():
                path = folder / 'checkpoint' / name
                assert campaign.sha(path) == digest, str(path)
                files[str(path)] = digest
            for path in folder.glob('*.json'):
                files[str(path)] = campaign.sha(path)
            files[str(folder / 'checkpoint/manifest.json')] = campaign.sha(folder / 'checkpoint/manifest.json')
            if result['classification'] != 'hard_pass_pending_review':
                continue
            assert not result['summary']['provider_failures'] and not result['summary']['budget']['unknown_usage_calls']
            cp = folder / 'checkpoint'
            trace = [json.loads(line) for line in (cp / 'trace.jsonl').read_text().splitlines()]
            samples = trace_samples(trace)
            trusted = lineage_records(cp)
            requests = []
            for path in cp.glob('*.api.jsonl'):
                requests.extend(e['reservation_id'] for e in map(json.loads, path.read_text().splitlines()) if e.get('kind') == 'request')
            assert len(requests) == len(set(requests))
            for rid in requests:
                receipt = db.execute('SELECT r.actual,r.status,o.operation_id,o.usage_json FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE r.id=?', (rid,)).fetchone()
                assert receipt['status'] == 'http_200' and type(receipt['actual']) is int
                assert json.loads(receipt['usage_json'])['total_tokens'] == receipt['actual'] and receipt['operation_id'] == campaign.OP_ID
            for sample in samples.values():
                source = trace[sample['input_index']]
                action_event = next(e for e in trace[sample['input_index'] + 1:sample['result_index']] if e['kind'] == 'coordinator_output')
                action = Action.model_validate(parse_json(action_event['message']['content']))
                state = json.loads(source['messages'][-1]['content'])
                assert state['state_version'] == action.state_version == sample['context_state_version']
                assert not public_input_issues(source['messages'], records=trusted, state_version=action.state_version)
                if action.action == 'delegate_workorder':
                    validate_delegation(state, action)
            verified.append({'task_id': result['task_id'], 'complete_episode_decisions': len(samples), 'actual_http200_receipts': len(requests), 'semantic_review_complete': False, 'eligible_for_training': False})
    recovery = campaign.read(campaign.OUT.parent / 'historical42_recovered/recovery_decision.json')
    for path, digest in recovery['source_files'].items():
        assert campaign.sha(path) == digest, path
    result = {'schema': 'interruption_resume_audit_v1', 'time_unix': time.time(),
        'batch': 4, 'teacher_execution_complete': True, 'new_api_calls': 0,
        'qualified_pending_semantic_review': verified, 'original_verdicts_unmodified': True,
        'provider_error': error, 'unknown_reservation_retained': unknown,
        'inflight': inflight, 'operation_requests': len(accounting),
        'known_actual_tokens': sum(r['actual'] for r in accounting if r['actual'] is not None),
        'unknown_actual_requests': 1, 'estimated_reservation_is_not_actual_usage': True,
        'provider_reported_reset_local': '2026-11-16 19:07:14 Asia/Shanghai',
        'provider_reset_is_not_usage_reconciliation': True,
        'next_teacher_batch': 5, 'teacher_continuation_blocked': True,
        'automatic_retry': False, 'source_files': files,
        'historical_recovery_reverified': {'rows': 42, 'episodes': 4, 'new_api_calls': 0},
        'reason': 'HTTP429 quota refusal; retain unknown token receipt and original stop; no teacher rerun or source-review gate bypass'}
    target = campaign.OUT / 'interruption_resume_audit.json'
    entry.driver.write_once(target, result)
    entry.driver.write_once(campaign.OUT / 'STOP_REQUESTED.json', {
        'reason': result['reason'], 'audit_path': str(target), 'audit_sha256': campaign.sha(target),
        'provider_reported_reset_local': result['provider_reported_reset_local'],
        'remove_only_after_explicit_recorded_incident_resolution': True,
        'original_35_task_user_grant_still_valid': True})
    return {k:v for k,v in result.items() if k != 'source_files'}

if __name__ == '__main__':
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
