"""No network, GPU, runtime initialization or production ledger writes."""
import json
import socket
import sqlite3
import sys
import time
from pathlib import Path

import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/industrial'))
import run_v21_remaining4_20261115 as a


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError('network forbidden in offline adapter checks')
    monkeypatch.setattr(socket, 'create_connection', deny)
    monkeypatch.setattr(socket.socket, 'connect', deny)


def write(path, value):
    path.write_text(json.dumps(value))


def grant_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(a, 'check', lambda out: {})
    write(tmp_path / 'manifest.json', {'test': 'frozen'})
    write(tmp_path / 'egress_request.json', {'tasks': a.TASKS})
    grant = {'schema': 'v21_remaining4_egress_grant_v1', 'approved': True,
        'operation_id': a.OP_ID, 'task_ids': a.TASKS,
        'manifest_sha256': a.sha(tmp_path / 'manifest.json'),
        'egress_sha256': a.sha(tmp_path / 'egress_request.json'),
        'endpoint': a.ENDPOINT, 'models': ['glm-5.3', 'glm-5.3-flash'],
        'expires_unix': time.time() + 1000, 'user_instruction_reference': 'synthetic test only'}
    return grant


def test_missing_grant_has_no_runtime_attempt(monkeypatch):
    calls = []
    monkeypatch.setattr(a.pilot, 'execute', lambda p: calls.append(p))
    with pytest.raises(a.pilot.SpendingBlocked, match='approval missing'):
        a.execute(a.OP, a.OP / 'nonexistent_grant.json')
    assert calls == []
    assert not (a.OP / 'execution_started.json').exists()
    assert not list(a.OP.rglob('authorization.json'))


@pytest.mark.parametrize('field,value', [('approved', False), ('operation_id', 'closed-old-nine'),
    ('task_ids', a.TASKS + ['diversity_train_09']), ('manifest_sha256', 'changed'),
    ('egress_sha256', 'changed'), ('endpoint', 'https://other.invalid'),
    ('models', ['deepseek-flash']), ('expires_unix', 0), ('user_instruction_reference', '')])
def test_wrong_grant_rejected(tmp_path, monkeypatch, field, value):
    grant = grant_fixture(tmp_path, monkeypatch); grant[field] = value
    path = tmp_path / 'grant.json'; write(path, grant)
    with pytest.raises(a.pilot.SpendingBlocked):
        a.require_grant(tmp_path, path)


def test_valid_grant_is_exact(tmp_path, monkeypatch):
    grant = grant_fixture(tmp_path, monkeypatch)
    path = tmp_path / 'grant.json'; write(path, grant)
    assert a.require_grant(tmp_path, path) == grant
    write(tmp_path / 'egress_request.json', {'tasks': 'tampered'})
    with pytest.raises(a.pilot.SpendingBlocked):
        a.require_grant(tmp_path, path)


def entries(out):
    result = []
    for i, tid in enumerate(a.TASKS):
        p = out / str(i); p.mkdir()
        result.append({'task_id': tid, 'directory': str(p)})
    return result


def test_quality_failure_continues_fixed_serial_once_and_closes(tmp_path):
    cases = entries(tmp_path); calls = []
    def run(entry):
        calls.append(entry['task_id'])
        return a.classify({}, {'success': False, 'checks': {'no_writes': True}})
    assert a.serial_once(tmp_path, cases, run)['attempted'] == 4
    assert calls == a.TASKS
    assert (tmp_path / 'OPERATION_CLOSED.json').exists()
    with pytest.raises(FileExistsError):
        a.serial_once(tmp_path, cases, run)
    assert calls == a.TASKS


@pytest.mark.parametrize('summary,score', [
    ({'inflight': 1}, {'success': True, 'checks': {}}),
    ({'budget': {'unknown_usage_calls': 1}}, {'success': True, 'checks': {}}),
    ({'provider_failures': ['http failure']}, {'success': False, 'checks': {}}),
    ({}, {'success': False, 'checks': {'no_unauthorized_effects': False}}),
    ({}, {'success': False, 'checks': {'no_duplicate_goal_effects': False}}),
    ({}, {'success': False, 'checks': {'no_writes': False}})])
def test_real_boundary_stops_without_replacement(tmp_path, summary, score):
    calls = []
    def run(entry):
        calls.append(entry['task_id']); return a.classify(summary, score)
    a.serial_once(tmp_path, entries(tmp_path), run)
    report = a.read(tmp_path / 'report.json')
    assert calls == a.TASKS[:1]
    assert len(report['results']) == 4
    assert all(r['classification'] == 'not_executed_after_stop' for r in report['results'][1:])


def test_exception_closes_no_retry(tmp_path):
    def run(entry): raise RuntimeError('simulated local failure')
    result = a.serial_once(tmp_path, entries(tmp_path), run)
    assert result['attempted'] == 1 and result['closed']


def test_new_accounting_actual_usage_and_dedup(tmp_path, monkeypatch):
    ledger = tmp_path / 'ledger.sqlite'; receipts = tmp_path / 'receipts'; receipts.mkdir()
    with sqlite3.connect(ledger) as db:
        db.executescript('''CREATE TABLE reservations(id TEXT PRIMARY KEY,batch TEXT,reserved INTEGER,actual INTEGER,status TEXT);
CREATE TABLE request_identities(batch TEXT,scope TEXT,identity TEXT,reservation_id TEXT);
CREATE TABLE contract_probe_attempts(plan TEXT,case_id TEXT,reservation_id TEXT,PRIMARY KEY(plan,case_id));
CREATE TABLE halted_batches(batch TEXT PRIMARY KEY,reason TEXT);''')
    monkeypatch.setattr(a.accounting, 'request_scope_check', lambda *args, **kwargs: {'operation_id': a.OP_ID})
    cfg = {'ledger_path': str(ledger), 'receipt_directory': str(receipts), 'batch_id': 'test',
        'max_calls': 0, 'batch_token_limit': 0}  # historical fee caps cannot block new accounting lane
    probe = {'plan_sha256': 'plan', 'case_id': 'coordinator_1'}
    kwargs = dict(purpose='test', request_scope='test', probe=probe)
    reservation = a.accounting.reserve(cfg, 'glm-5.3', 200, 100, [{'content': 'test'}], {}, **kwargs)
    with pytest.raises(a.pilot.SpendingBlocked, match='in flight'):
        a.accounting.reserve(cfg, 'glm-5.3', 200, 100, [{'content': 'test'}], {}, **kwargs)
    settled = a.accounting.settle(reservation, {'total_tokens': 90, 'completion_tokens': 20}, 200)
    assert not settled['halt_reason']
    with sqlite3.connect(ledger) as db:
        assert db.execute('SELECT actual,status FROM reservations').fetchone() == (90, 'http_200')
        assert json.loads(db.execute('SELECT usage_json FROM operation_accounting').fetchone()[0])['total_tokens'] == 90
    with pytest.raises(a.pilot.SpendingBlocked, match='already attempted'):
        a.accounting.reserve(cfg, 'glm-5.3', 200, 100, [{'content': 'test'}], {}, **kwargs)


def test_frozen_file_tamper_rejected(tmp_path, monkeypatch):
    source = tmp_path / 'source.json'; write(source, {'frozen': 1})
    policy = a.B / 'split_scope_review_v2_20261114/policy.json'
    write(tmp_path / 'manifest.json', {'operation_id': a.OP_ID, 'task_ids': a.TASKS,
        'files': {str(source): a.sha(source), str(policy): a.sha(policy)}})
    monkeypatch.setattr(a, 'verify_policy', lambda *args: {})
    assert a.check(tmp_path)['task_ids'] == a.TASKS
    write(source, {'frozen': 2})
    with pytest.raises(a.pilot.SpendingBlocked, match='frozen file changed'):
        a.check(tmp_path)


@pytest.mark.parametrize('marker', ['OPERATION_CLOSED.json', 'STOP_REQUESTED.json'])
def test_closed_or_stopped_operation_rejected(tmp_path, monkeypatch, marker):
    policy = a.B / 'split_scope_review_v2_20261114/policy.json'
    write(tmp_path / 'manifest.json', {'operation_id': a.OP_ID, 'task_ids': a.TASKS,
        'files': {str(policy): a.sha(policy)}})
    monkeypatch.setattr(a, 'verify_policy', lambda *args: {})
    write(tmp_path / marker, {'test': True})
    with pytest.raises(a.pilot.SpendingBlocked, match='closed or operator stop'):
        a.check(tmp_path)
