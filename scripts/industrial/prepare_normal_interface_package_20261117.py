"""Freeze a new teacher proposal after local checks, without executing it."""
import argparse
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from run_normal_primary_20261117 import ROOT, prepare, require_grant, sha


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    with path.open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main(out):
    base = ROOT / 'artifacts/industrial/normal_primary_20261117'
    checks = base / 'interface_preparation_v1'
    replay_path = checks / 'recovery_audit_v4/report.json'
    reference_path = checks / 'complete_scripted_validation_v2/report.json'
    replay, reference = read(replay_path), read(reference_path)
    assert replay['status'] == 'local_recovery_and_interface_replay_passed'
    assert reference['status'] == 'passed' and len(reference['cases']) == 4
    assert all(c['program_success_reference_only'] and c['error'] is None for c in reference['cases'])
    assert replay['model_or_external_calls'] == reference['model_or_external_calls'] == 0
    suite = ET.parse(checks / 'regression_final.xml').getroot()
    tests = suite.findall('.//testcase')
    assert len(tests) == 161 and not suite.findall('.//failure') and not suite.findall('.//error')
    files = {}
    for report in (replay, reference):
        for name, expected in report['source_files'].items():
            assert sha(name) == expected, name
            files[name] = expected
    for path in [replay_path, reference_path, checks / 'regression_final.xml',
                 checks / 'regression_final.log', checks / 'local_audit_attempts.json',
                 Path(__file__).resolve(), ROOT / 'scripts/industrial/run_normal_primary_20261117.py']:
        files[str(path.resolve())] = sha(path)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    readiness = {'status': 'local_interface_verified_no_model_gain', 'software_commit': commit,
                 'related_tests': 161, 'complete_scripted_paths': 4,
                 'max_scripted_request_bytes': reference['max_request_bytes'],
                 'model_or_external_calls': 0, 'new_training_rows': 0,
                 'model_success_rate_improvement_proven': False, 'files': files}
    write(checks / 'preparation_readiness.json', readiness)
    prior = read(base / 'teacher3_expert_report_capacity_v1/plan.json')
    result = prepare(out, prior['common_budget_report'], stage='teacher',
                     context_profile=prior['context_profile'], expert_settings=prior['expert_settings'],
                     input_capacity_profile=prior['input_capacity_profile'])
    plan = read(out / 'plan.json')
    assert [c['latest_campaign_record']['disposition'] for c in plan['cases']] == [
        'complete_failure_retained', 'complete_failure_retained', 'unstarted']
    for name, expected in plan['frozen_files'].items():
        assert sha(name) == expected, name
    # Actual old grant must be refused before any execute/model/API action.
    try:
        require_grant(out, base / 'teacher3_expert_report_capacity_v1/explicit_user_egress_grant.json')
    except AssertionError:
        pass
    else:
        raise AssertionError('Old grant unexpectedly accepted for a new proposal')
    assert not (out / 'started.json').exists() and not (out / 'explicit_user_egress_grant.json').exists()
    report = {'status': 'prepared_pending_new_exact_approval', 'software_commit': commit,
              'operation_id': plan['operation_id'], 'plan_sha256': sha(out / 'plan.json'),
              'scope_sha256': sha(out / 'egress_scope_NOT_AUTHORIZED.json'),
              'frozen_files_verified': len(plan['frozen_files']), 'old_grant_rejected': True,
              'requests_sent': 0, 'started': False, 'new_training_rows': 0,
              'new_baseline_sft_grpo_test_started': False, 'preparation': result}
    write(out / 'local_package_verification.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args().out.resolve())
