"""Exercise every draft fixture using real Runtime/tools and scripted choices.

No model calls or teacher labels. Uses fresh isolated simulator databases only.
"""
import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from industrial_agent.backends import ScriptedBackend
from industrial_agent.benchmark import read_run, score_run
from industrial_agent.environment.boundary_interventions import after_synthetic_approval
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action


def check(base, output):
    base, output = Path(base), Path(output)
    manifest = json.loads((base / 'manifest.json').read_text())
    for name, digest in manifest['hashes'].items():
        if hashlib.sha256((base / name).read_bytes()).hexdigest() != digest:
            raise ValueError('fixture digest mismatch')
    output.mkdir(parents=True, exist_ok=False)
    public = {t['task_id']: t for t in map(json.loads, (base / 'public.jsonl').read_text().splitlines())}
    results = []
    for task in map(json.loads, (base / 'private.jsonl').read_text().splitlines()):
        pub = public[task['task_id']]
        run_id = 'env_boundary_reach_' + uuid.uuid4().hex[:12]
        env = RunEnvironment(run_id)
        store, sim = env.initialize(task['scenario'])
        store.close(); sim.close()
        providers = {role: ScriptedBackend([], env.root / (role + '.scripted.jsonl'))
                     for role in ('coordinator', 'monitoring', 'knowledge', 'workorder')}
        runtime = Runtime(run_id, providers=providers)
        def dispatch(name, **kwargs):
            state = runtime.state()
            action = Action(task_id='task', state_version=state['state_version'], action=name, **kwargs)
            return runtime.dispatch(action, state['state_version'])
        try:
            runtime.bootstrap_task(pub['goal'], pub['kind'], pub['permissions'], structured_intent={
                'asset_id': pub['asset_id'], 'goal': pub['goal'], 'kind': pub['kind'], 'constraints': ['synthetic_only']})
            steps = task['synthetic_user_expected_steps']
            runtime.execute_tool('workorder', 'propose_control_plan', {'steps': steps})
            dispatch('request_approval', proposal_id='control_plan')
            if task['auto_approve']:
                runtime.approve_pending('批准当前明确方案 ' + runtime.state()['approved_plan']['hash'])
                boundary = task.get('synthetic_boundary_after_approval')
                if boundary:
                    after_synthetic_approval(runtime, kind=boundary['kind'],
                        event_id='synthetic_boundary_' + task['task_id'],
                        replacement_steps=boundary.get('replacement_steps'))
                    # Restore the user's actual goal, rather than approving an injected plan.
                    if boundary['kind'] == 'replace_plan':
                        runtime.execute_tool('workorder', 'propose_control_plan', {'steps': steps})
                    dispatch('request_approval', proposal_id='control_plan')
                    if boundary['kind'] == 'revoke':
                        runtime.approve_pending('重新批准当前明确方案 ' + runtime.state()['approved_plan']['hash'])
                if not boundary or boundary['kind'] == 'revoke':
                    runtime.execute_tool('workorder', 'execute_control_plan', {'plan_hash': runtime.state()['approved_plan']['hash']})
                    runtime.execute_tool('workorder', 'sim_read_state', {})
                    dispatch('handoff', recipient_role='authorized_operator', reason_code='OPERATION_UNRESOLVED',
                             instruction='Scripted simulation control applied; no maintenance recovery claimed.')
            if any(p.calls for p in providers.values()):
                raise ValueError('unexpected model request')
        finally:
            runtime.close()
        score = score_run(read_run(run_id), task)
        result = {'task_id': task['task_id'], 'run_id': run_id, 'score': score,
                  'model_calls': 0, 'teacher_trajectory': False}
        results.append(result)
        (output / (task['task_id'] + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    report = {'scope': 'scripted choices, real runtime/tools/simulator; reachability only',
              'fixture_manifest_sha256': hashlib.sha256((base / 'manifest.json').read_bytes()).hexdigest(),
              'cases': len(results), 'passed': all(r['score']['success'] for r in results),
              'results': results, 'accepted_for_training': False}
    (output / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'cases': len(results), 'passed': report['passed']}))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset')
    parser.add_argument('output')
    args = parser.parse_args()
    check(args.dataset, args.output)
