"""Recover the previously admitted V6 increment omitted by the later merge chain.

No new teacher/reviewer calls and no historical failure relabels. Recheck the
complete original source, original review and real ledger before final merge.
"""
import base64
import collections
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_expansion_campaign_20261116 as campaign
from audit_public_input_scope_v2_20261114 import lineage_records, public_input_issues
from audit_teacher_data import trace_samples
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import validate
from split_policy_gate_v2_20261114 import verify_policy

OLD = campaign.B / 'reset_additive_candidate_20261114'
EXPORT = campaign.B / 'reset_source_export_v6_20261114'
REVIEW = campaign.B / 'reset_review_v6_20261114'
OUT = campaign.OUT.parent / 'historical42_recovered'


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def write(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def recover():
    assert not OUT.exists(), 'Preserve recovered source and decisions'
    old = campaign.read(OLD / 'manifest.json')
    assert campaign.read(OLD / 'source_admission.json')['status'] == 'accepted_complete_episodes_after_source_and_independent_review'
    files = dict(old['frozen_inputs'])
    for path, digest in files.items():
        assert campaign.sha(path) == digest, path
    raw = (OLD / 'train.jsonl').read_bytes().splitlines(keepends=True)[1190:]
    candidate = [json.loads(line) for line in raw]
    assert len(candidate) == 42 and b''.join(raw) == (EXPORT / 'train_candidate.jsonl').read_bytes()
    current = rows(campaign.B / 'v21_final_candidate_20261115/train.jsonl')
    assert not {r['sample_hash'] for r in current} & {r['sample_hash'] for r in candidate}
    tasks = [e['task_id'] for e in old['episodes']]
    verify_policy(campaign.POLICY, campaign.sha(campaign.POLICY), tasks)
    plan = campaign.read(REVIEW / 'plan.json')
    report = campaign.read(REVIEW / 'report.json')
    assert len(plan['cases']) == len(report['results']) == 25 and report['reviewed_rows'] == 42
    assert campaign.sha(plan['data']) == plan['data_sha256'] == campaign.sha(EXPORT / 'train_candidate.jsonl')
    ledger_path = campaign.read(campaign.CONTROL)['ledger_path']
    judgments = {}
    review_receipts = []
    teacher_receipts = []
    with sqlite3.connect('file:' + ledger_path + '?mode=ro', uri=True) as db:
        for case, result in zip(plan['cases'], report['results']):
            assert case['case_id'] == result['case_id'] and case['body_sha256'] == value_sha(case['body'])
            assert result['transport_and_format_passed'] and result['calibration_passed'] and not result.get('financial_halt')
            response_path = REVIEW / (result['reservation_id'] + '_response.json')
            response = campaign.read(response_path)
            data = response['data']
            if 'raw_response_b64' in response:
                raw_response = base64.b64decode(response['raw_response_b64'], validate=True)
                assert hashlib.sha256(raw_response).hexdigest() == response['raw_response_sha256']
                assert json.loads(raw_response) == data
            assert response['body_sha256'] == case['body_sha256'] and data['model'] == 'deepseek-flash'
            assert data['choices'][0]['finish_reason'] == 'stop'
            assert validate(data['choices'][0]['message'], case['rows']) == result['judgment']
            receipt = db.execute('SELECT actual,status FROM reservations WHERE id=?', (result['reservation_id'],)).fetchone()
            assert receipt and receipt[0] == data['usage']['total_tokens'] == result['usage']['total_tokens'] and receipt[1] == 'http_200'
            review_receipts.append({'reservation_id': result['reservation_id'], 'actual_tokens': receipt[0], 'case_id': case['case_id']})
            files[str(response_path)] = campaign.sha(response_path)
            for row in result['judgment']['rows']:
                if row['row'] >= 0:
                    assert row['row'] not in judgments
                    judgments[row['row']] = row
        assert set(judgments) == set(range(42)) and all(j['verdict'] == 'acceptable' for j in judgments.values())
        for episode in old['episodes']:
            chosen = [r for r in candidate if r['episode_id'] == episode['run_id']]
            checkpoint = Path(chosen[0]['source_trace']).parent
            cm = campaign.read(checkpoint / 'manifest.json')
            for name, digest in cm['files'].items():
                assert campaign.sha(checkpoint / name) == digest
                files[str(checkpoint / name)] = digest
            exact = trace_samples(rows(checkpoint / 'trace.jsonl'))
            assert {r['sample_hash'] for r in chosen} == set(exact)
            trusted = lineage_records(checkpoint)
            for row in chosen:
                action = Action.model_validate(json.loads(row['completion']))
                state = json.loads(row['messages'][-1]['content'])
                assert state['state_version'] == action.state_version == row['source_state_version']
                assert hashlib.sha256(json.dumps([row['messages'], row['completion']], ensure_ascii=False, sort_keys=True).encode()).hexdigest() == row['sample_hash']
                assert not public_input_issues(row['messages'], records=trusted, state_version=action.state_version)
                if action.action == 'delegate_workorder':
                    validate_delegation(state, action)
            for path in checkpoint.glob('*.api.jsonl'):
                events = rows(path)
                responses = {e['request']: e for e in events if e['kind'] == 'response'}
                for request in [e for e in events if e['kind'] == 'request']:
                    rid = request['reservation_id']
                    response = responses[request['request']]
                    receipt = db.execute('SELECT actual,status FROM reservations WHERE id=?', (rid,)).fetchone()
                    assert receipt and receipt[1] == 'http_200' and receipt[0] == response['validated_usage']['total_tokens']
                    teacher_receipts.append({'reservation_id': rid, 'actual_tokens': receipt[0]})
    for path in [Path(__file__).resolve(), campaign.POLICY, OLD / 'manifest.json', OLD / 'train.jsonl',
                 EXPORT / 'evidence_index.jsonl', REVIEW / 'plan.json', REVIEW / 'report.json']:
        files[str(path)] = campaign.sha(path)
    OUT.mkdir()
    (OUT / 'eligible_new_rows.jsonl').write_bytes(b''.join(raw))
    (OUT / 'row_sources.jsonl').write_bytes((EXPORT / 'evidence_index.jsonl').read_bytes())
    write(OUT / 'recovery_decision.json', {
        'status': 'verified_previously_admitted_increment_recovered_pending_final_merge',
        'rows': 42, 'episodes': old['episodes'], 'old_current1300_rows_modified': False,
        'whole_episodes_preserved': True, 'new_api_calls': 0, 'historical_review_calls_reused': 25,
        'historical_review_actual_tokens': sum(r['actual_tokens'] for r in review_receipts),
        'historical_review_receipts': review_receipts, 'historical_teacher_receipts': teacher_receipts,
        'raw_review_counts': dict(collections.Counter(j['verdict'] for j in judgments.values())),
        'raw_review_labels_changed': False, 'source_overrides': [],
        'current_public_input_and_delegation_checks_passed': True,
        'old_hard_failure04_and_failure10_preserved': True,
        'gap_effect': 'Another complete target-mismatch episode recovered from old V6 case02; it is not a rerun or a new independent mechanism.',
        'historical_runtime_not_credit_for_current_uniform17': True, 'accepted_for_sft': False,
        'source_files': files, 'recovered_rows_sha256': campaign.sha(OUT / 'eligible_new_rows.jsonl')})
    return {'recovered_rows': 42, 'recovered_episodes': 4, 'new_api_calls': 0,
            'historical_review_calls_reused': 25, 'teacher_receipts_reverified': len(teacher_receipts)}


if __name__ == '__main__':
    print(json.dumps(recover(), ensure_ascii=False), flush=True)
