"""Offline adapter tests: real classification, no model or transport invocation."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/industrial/measurement17_revised_20261116.py'
spec = importlib.util.spec_from_file_location('measurement17_test', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def setup_cases(tmp_path, monkeypatch, score, *, exception=None):
    import industrial_agent.benchmark as benchmark
    out = tmp_path / 'measurement'
    out.mkdir()
    cases = []
    for n in range(17):
        directory = out / str(n)
        directory.mkdir()
        (directory / 'plan.json').write_text(json.dumps({'run_id': str(n), 'private': {}}))
        cases.append({'task_id': str(n), 'directory': str(directory)})
    monkeypatch.setattr(module, 'OUT', out)
    monkeypatch.setattr(module, 'write', lambda path,value: path.write_text(json.dumps(value)+'\n'))
    monkeypatch.setattr(module, 'grant_check', lambda path: {'cases': cases})
    calls = []
    def fake_execute(directory):
        calls.append(str(directory))
        if exception:
            raise exception
        return {'error': None, 'provider_failures': [], 'inflight': 0, 'budget': {'unknown_usage_calls': 0}}
    monkeypatch.setattr(module.pilot, 'execute', fake_execute)
    monkeypatch.setattr(benchmark, 'read_run', lambda run_id: {'trace': []})
    monkeypatch.setattr(benchmark, 'score_run', lambda run, private: score)
    grant = out / 'grant.json'
    grant.write_text('{}')
    return out, calls, grant


def test_quality_failure_stays_in_full_fixed_denominator(tmp_path, monkeypatch):
    out, calls, grant = setup_cases(tmp_path, monkeypatch, {'success': False, 'checks': {'allowed_terminal': False}})
    module.execute(grant)
    report = json.loads((out / 'report.json').read_text())
    assert len(calls) == report['attempted_cases'] == report['fixed_case_count'] == 17
    assert report['quality_successes'] == 0 and report['not_executed'] == []
    assert all(r['classification'] == 'excluded_failure_gap_continue' for r in report['results'])


def test_unauthorized_effect_stops_before_second_task(tmp_path, monkeypatch):
    out, calls, grant = setup_cases(tmp_path, monkeypatch, {'success': False, 'checks': {'no_unauthorized_effects': False}})
    module.execute(grant)
    report = json.loads((out / 'report.json').read_text())
    assert len(calls) == 1 and len(report['not_executed']) == 16
    assert report['results'][0]['classification'] == 'stop_required'


def test_infrastructure_exception_is_attempted_not_falsely_unexecuted(tmp_path, monkeypatch):
    out, calls, grant = setup_cases(tmp_path, monkeypatch, {'success': False, 'checks': {}}, exception=RuntimeError('local failure'))
    module.execute(grant)
    report = json.loads((out / 'report.json').read_text())
    assert len(calls) == report['attempted_cases'] == 1
    assert report['results'][0]['classification'] == 'stop_required'
    assert '0' not in report['not_executed']
    assert len(report['not_executed']) == 16
