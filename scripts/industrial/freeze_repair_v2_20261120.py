"""Freeze a replacement protocol and three new, unstarted operation packages.

Preparation is offline. No previous grant or execute marker is transferred.
"""
import json
from pathlib import Path
import shutil
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).resolve().parent)]
import run_system_agents_20261120 as runner
from industrial_agent.system_agents import VERSION


def main():
    out = runner.ARTIFACTS / 'repair_v2'
    engineering = out / 'engineering'
    required = ['accepted_system_regression.xml', 'domain_scoped_regression.xml', 'context_reference_regression.xml']
    checks = {}
    for name in required:
        path = engineering / name
        tree = ElementTree.parse(path)
        suites = list(tree.getroot().iter('testsuite'))
        assert suites and all(int(s.get('failures', 0)) == int(s.get('errors', 0)) == 0 for s in suites)
        checks[name] = {'tests': sum(int(s.get('tests', 0)) for s in suites), 'sha256': runner.sha(path)}
    assert checks[required[0]]['tests'] >= 54 and checks[required[1]]['tests'] >= 135
    assert checks[required[2]]['tests'] >= 3
    evidence = json.loads((engineering / 'closed_failure_evidence.json').read_text())
    assert all(r['unknown_usage_calls'] == 0 and r['live_operation_rows_match_raw'] for r in evidence['cases'])
    assert (engineering / 'local_token_preflight.json').is_file()
    local = json.loads((engineering / 'local_token_preflight.json').read_text())
    assert local['health']['token_count_preflight_supported'] and local['generation_requested'] is False
    packages = []
    for name, parent, split, coordinator, dataset in [
        ('base_dev9_frozen', 'base_dev9_frozen', 'dev', 'local', runner.DATA),
        ('teacher_canary_frozen', 'teacher_canary_frozen', 'diagnostic', 'teacher', ROOT / 'data/industrial/system_open_normal_20261120'),
        ('teacher_collection_frozen', 'teacher_collection_frozen', 'collection', 'teacher', ROOT / 'data/industrial/system_open_normal_20261120')]:
        destination = out / name
        manifest = runner.prepare(destination, split, coordinator, dataset, runner.ARTIFACTS / parent)
        packages.append({'name': name, 'path': str(destination), 'operation_id': manifest['operation_id'],
                         'manifest_sha256': runner.sha(destination / 'manifest.json'),
                         'cases': len(manifest['cases']), 'started': False, 'new_grant_present': False,
                         'prior_grant_sha256': runner.sha(runner.ARTIFACTS / parent / 'current_operation_grant.json')})
    snapshot = out / 'frozen_source'
    files = runner.sources()
    extra = [Path(__file__), ROOT / 'docs/industrial/BASE9_REPAIR_V2_ACCEPTANCE_20261120.md']
    extra += list((ROOT / 'tests/industrial/system_agents').glob('*.py'))
    files.update({str(p.resolve()): runner.sha(p) for p in extra})
    for source, expected in files.items():
        source = Path(source)
        target = snapshot / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        assert runner.sha(target) == expected
    scope = {'protocol': VERSION, 'scoring': 'normal_raw_state_v2', 'source_sha256': files,
             'engineering_checks': checks, 'packages': packages,
             'original_closed_operation': evidence['closed_operation'],
             'old_records_preserved': True, 'old_execute_reopened': False,
             'fixed_attempts': {'base_dev': 9, 'teacher_first': 3, 'teacher_extension': 18},
             'already_authorized_unstarted_attempts_replaced': 27,
             'incremental_retests_needing_confirmation': ['normal_dev_01', 'normal_dev_02', 'normal_dev_03'],
             'incremental_upper_bounds': {'api_calls': 360, 'task_tokens': 3840000},
             'all_new_packages_upper_bounds': {'api_calls': 3600, 'task_tokens': 38400000},
             'unchanged_per_task': {'coordinator_steps': 60, 'expert_steps_per_delegation': 8,
                 'api_calls': 120, 'tool_calls': 240, 'task_tokens': 1280000,
                 'request_bytes': 128000, 'local_context': 32768, 'local_output_reserve': 4096},
             'authorization': 'pending actual confirmation of incremental retests and new package binding; previous grants not reused',
             'ordinary_quality_failures_continue': True, 'engineering_unknown_or_user_stop_halts': True,
             'teacher_and_baseline_accounting_independent': True,
             'teacher_extension_condition': 'qualified complete teacher episode; fixed 18 attempts, no replenishment',
             'external_review_authorized': False, 'external_review_requests_sent': 0,
             'sft_admission': 'complete program success plus independent whole-episode semantic acceptance; dev excluded',
             'base_three_of_nine_is_not_training_gate': True,
             'new_model_tasks_started': 0}
    runner.write(out / 'protocol_freeze.json', scope)
    commands = ['# Use only after the actual incremental scope is confirmed.',
                '# Save the actual answer as repair_v2/actual_user_reply.txt, then bind each new package.']
    python = '/opt/data/private/industrial-persistent/env-system-agent/bin/python'
    for package in packages:
        commands.append(f"{python} scripts/industrial/run_system_agents_20261120.py authorize --output {package['path']} --reply-file {out}/actual_user_reply.txt")
    commands += ['# Baseline and teacher pilot are independent; quality failures continue all cases in each.',
                 '# Engineering, unknown effects/usage or user stop: stop all further packages.']
    for name in ['teacher_canary_frozen', 'base_dev9_frozen']:
        commands.append(f'{python} scripts/industrial/run_system_agents_20261120.py execute --output {out}/{name}')
    commands += ['# Extension is NOT an automatic success-quota refill.',
                 '# Execute the fixed collection package after a qualified complete teacher episode.',
                 '# External semantic review needs a separately prepared exact-body package and authorization.',
                 '# Prepare tokenized SFT only from independently admitted train/validation whole episodes.']
    (out / 'commands_after_authorization.txt').write_text('\n'.join(commands) + '\n')
    print(json.dumps({'protocol': VERSION, 'tests': checks, 'packages': packages,
                      'incremental_retests': 3, 'model_requests_sent': 0}, ensure_ascii=False, indent=2))


if __name__ == '__main__':main()
