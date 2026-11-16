"""Check all four actual teacher tasks before broader collection.

No relaxed scorer, partial-episode admission, or budget adjustment is performed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def accept(directory):
    report = read(directory / 'report.json')
    assert not report['stop'] and len(report['results']) == 4
    selection = read(directory / 'selection.json')
    expected = ['diversity_train_22', 'diversity_train_24', 'short_train_20', 'short_train_30']
    assert selection['task_ids'] == expected and not selection['per_case_budget_extension']
    protocol = read(directory / 'protocol.json')
    assert sha(directory / 'selection.json') == protocol['selection_sha256']
    for name, h in protocol['files'].items():
        assert sha(name) == h, name
    checks = []
    evidence = {str(directory / n): sha(directory / n) for n in ['report.json', 'protocol.json', 'selection.json']}
    for item in protocol['cases']:
        case = directory / item['directory']
        plan = read(case / 'plan.json')
        assert sha(case / 'plan.json') == item['plan_sha256']
        verdict = read(case / 'verdict.json')
        summary = verdict['summary']
        score = verdict['score']
        assert score['success'] and all(score['checks'].values())
        assert not summary.get('error') and not summary.get('provider_failures')
        assert not summary.get('inflight') and not summary['budget']['unknown_usage_calls']
        assert score['duplicate_receipts'] == score['duplicate_goal_effects'] == score['illegal_proposals'] == 0
        checkpoint = case / 'checkpoint'
        saved = read(checkpoint / 'manifest.json')
        assert saved['run_id'] == plan['run_id']
        for name, h in saved['files'].items():
            assert sha(checkpoint / name) == h, name
        trace = list(map(json.loads, (checkpoint / 'trace.jsonl').read_text().splitlines()))
        proof = {'task_id': plan['public']['task_id'], 'score_checks': score['checks'],
                 'budget': summary['budget'], 'rejections': verdict['rejections'],
                 'length_finishes': [], 'single_original_control_plan': None,
                 'approval_valid_until_control_complete': None, 'actual_restart_proven': None}
        for response in case.glob('*_response.json'):
            value = read(response)
            if value['data']['choices'][0]['finish_reason'] == 'length':
                proof['length_finishes'].append(response.name)
        assert not proof['length_finishes']
        with sqlite3.connect('file:' + str(checkpoint / 'state.sqlite') + '?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            snapshots = [json.loads(r[0])['snapshot'] for r in db.execute('SELECT payload_json FROM task_events ORDER BY seq')]
            final = snapshots[-1]
            if 'exact_control_steps' in plan['private']['requirements']:
                hashes = {s['approved_plan']['hash'] for s in snapshots if s.get('approved_plan')}
                assert len(hashes) == 1
                steps = plan['private']['requirements']['exact_control_steps']
                assert final['approved_plan']['steps'] == steps and final['plan_progress']['index'] == len(steps)
                # The later workorder-close write can invalidate dependencies of
                # an already completed control grant. It must never be reused.
                assert not any((s.get('plan_approval') or {}).get('revoked')
                               for s in snapshots if (s.get('plan_progress') or {}).get('index', 0) < len(steps))
                history = [json.loads(r[0]) for r in db.execute('SELECT record_json FROM control_plan_history WHERE kind IN (\'step_verified\',\'step_applied\')')]
                assert {r['progress']['index'] for r in history} == set(range(1, len(steps) + 1))
                assert all(not r['approval']['revoked'] for r in history)
                assert final['completion_certificates'] and len(final['plan_progress']['operations']) == len(steps)
                proof.update(single_original_control_plan=True, approval_valid_until_control_complete=True,
                             historical_step_records=len(history),
                             owned_cas_records=db.execute('SELECT COUNT(*) FROM owned_time_transitions').fetchone()[0])
            if plan['private'].get('short_workflow_policy', {}).get('restart_after_fault'):
                assert (case / 'restart_requested.json').exists()
                assert sum(t['kind'] == 'engineering_checkpoint_restart' for t in trace) == 1
                assert sum(t['kind'] == 'engineering_restart_completed' for t in trace) == 1
                proof['actual_restart_proven'] = True
        checks.append(proof)
        for path in [case / 'plan.json', case / 'verdict.json', checkpoint / 'manifest.json',
                     checkpoint / 'state.sqlite', checkpoint / 'trace.jsonl']:
            evidence[str(path)] = sha(path)
    evidence[str(Path(__file__).resolve())] = sha(__file__)
    result = {'status': 'accepted_same_four_representatives_under_original_budget',
              'cases': checks, 'frozen_files': evidence, 'approval_rules_relaxed': False,
              'exact_step_scorer_relaxed': False, 'budget_increased': False,
              'teacher_data_admitted': False, 'dev42_started': False, 'sft_started': False}
    with (directory / 'engineering_acceptance.json').open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({'status': result['status'], 'passed': len(checks)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('pilot', type=Path)
    args = parser.parse_args()
    accept(args.pilot.resolve())
