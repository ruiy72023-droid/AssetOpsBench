"""Accounting-only API lane for the user's current, explicitly scoped operation.

No project/token/call/CNY/point allowance or historical financial halt gates.
Keep durable reservations, actual usage, unique requests, and serial execution.
The historical financial policy and runtime/business authorization stay intact.
"""
import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path

from industrial_agent.spending import SpendingBlocked, persist, settle as original_settle


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def value_sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def waiver(cfg):
    ref = cfg.get('operation_fee_waiver') or {}
    path = Path(ref.get('path', '/nonexistent-operation-waiver'))
    if not path.is_file() or sha(path) != ref.get('sha256'):
        raise SpendingBlocked('current-operation fee waiver missing or changed')
    proof = json.loads(path.read_text())
    if proof.get('schema') != 'current_operation_accounting_only_v1' or proof.get('user_authorized') is not True:
        raise SpendingBlocked('fee waiver is not explicitly authorized')
    if Path(proof['operation_root'], 'OPERATION_CLOSED.json').exists():
        raise SpendingBlocked('current operation already closed')
    return proof


def request_scope_check(cfg, model, purpose, request_scope, task_scope, body, probe):
    proof = waiver(cfg); root = Path(proof['operation_root']).resolve()
    plan_path = Path(cfg['operation_plan']).resolve()
    if not plan_path.is_relative_to(root):
        raise SpendingBlocked('request outside current operation')
    plan = json.loads(plan_path.read_text())
    plan_digest = (hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True,
                       separators=(',', ':'), allow_nan=False).encode()).hexdigest()
                   if model in {'glm-5.3', 'glm-5.3-flash'} else value_sha(plan))
    if probe is None or probe.get('plan_sha256') != plan_digest:
        raise SpendingBlocked('request does not bind current frozen plan')
    if model in {'glm-5.3', 'glm-5.3-flash'}:
        if plan['public']['task_id'] not in proof['task_ids'] or purpose != 'bounded_boundary_budget_pilot':
            raise SpendingBlocked('teacher task outside authorized operation')
        role = Path(request_scope).name.removesuffix('.api.jsonl')
        expected = Path('/opt/industrial-runtime/runs') / plan['run_id'] / (role + '.api.jsonl')
        if (role not in plan['models'] or plan['models'][role] != model
                or str(expected) != request_scope or task_scope != plan['task_scope']):
            raise SpendingBlocked('teacher model/role/task scope mismatch')
    elif model == 'deepseek-flash':
        if purpose != 'source_bound_semantic_review_20261114' or request_scope != str(plan_path.parent / 'review.api.jsonl'):
            raise SpendingBlocked('review outside current operation')
        matches = [c for c in plan['cases'] if c['case_id'] == probe.get('case_id')]
        if len(matches) != 1 or matches[0]['body_sha256'] != value_sha(body):
            raise SpendingBlocked('review body outside frozen selection')
    else:
        raise SpendingBlocked('model outside current operation')
    return proof


def reserve(cfg, model, input_bytes, maximum, messages, options, *, purpose, request_scope, task_scope=None, probe=None):
    proof = request_scope_check(cfg, model, purpose, request_scope, task_scope, options, probe)
    ledger, journal = Path(cfg['ledger_path']), Path(cfg['receipt_directory'])
    if not ledger.is_file():
        raise SpendingBlocked('existing ledger missing; never reset historical spend')
    if type(maximum) is not int or maximum <= 0:
        raise SpendingBlocked('invalid technical output size')
    identity = value_sha([model, messages, {k: v for k, v in options.items() if k not in {'messages', 'max_tokens'}}, purpose])
    rid = uuid.uuid4().hex; amount = input_bytes + maximum
    with sqlite3.connect(ledger, timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL'); db.execute('BEGIN IMMEDIATE')
        # Concurrency and replay checks protect records and operation semantics,
        # not a monetary allowance. Old financial halts are not consulted.
        if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:
            raise SpendingBlocked('another request is still in flight')
        if db.execute('select 1 from request_identities where batch=? and scope=? and identity=?',
                      (cfg['batch_id'], request_scope, identity)).fetchone():
            raise SpendingBlocked('same request already attempted; no automatic replay')
        if db.execute('select 1 from contract_probe_attempts where plan=? and case_id=?',
                      (probe['plan_sha256'], probe['case_id'])).fetchone():
            raise SpendingBlocked('same planned request already attempted')
        db.execute('insert into reservations values (?,?,?,NULL,?)', (rid, cfg['batch_id'], amount, 'reserved'))
        db.execute('insert into request_identities values (?,?,?,?)', (cfg['batch_id'], request_scope, identity, rid))
        db.execute('insert into contract_probe_attempts values (?,?,?)', (probe['plan_sha256'], probe['case_id'], rid))
        db.execute('create table if not exists operation_accounting (reservation_id text primary key,operation_id text,model text,usage_json text)')
        db.execute('insert into operation_accounting values (?,?,?,NULL)', (rid, proof['operation_id'], model))
    persist(journal, {'event': 'reserved', 'reservation_id': rid, 'batch': cfg['batch_id'],
                     'model': model, 'reserved_tokens': amount, 'input_bytes_with_overhead': input_bytes,
                     'max_output_tokens': maximum, 'purpose': purpose, 'account_point_reservations': [],
                     'cash_reservation': None, 'operation_id': proof['operation_id'],
                     'fee_guard': 'disabled_by_current_user_instruction', 'time': time.time()})
    return {'id': rid, 'config': cfg, 'reserved_tokens': amount, 'max_output_tokens': maximum,
            'account_quota_quotes': [], 'cash_quote': None, 'operation_id': proof['operation_id']}


def settle(reservation, usage, http_status, *, failure_reason=None):
    result = original_settle(reservation, usage, http_status, failure_reason=failure_reason)
    cfg = reservation['config']
    with sqlite3.connect(cfg['ledger_path'], timeout=30) as db:
        db.execute('update operation_accounting set usage_json=? where reservation_id=?',
                   (json.dumps(usage, ensure_ascii=False), reservation['id']))
    persist(Path(cfg['receipt_directory']), {'event': 'operation_usage', 'reservation_id': reservation['id'],
            'operation_id': reservation['operation_id'], 'usage': usage, 'http_status': http_status,
            'platform_billed_cny_verified': False, 'fee_guard': 'disabled', 'time': time.time()})
    return result


def require_task_envelope(budget, tasks=1, *, task_scope=None):
    import os
    cfg = json.loads(Path(os.environ['INDUSTRIAL_API_SPENDING_CONTROL']).read_text())
    waiver(cfg)
    # No reservation for a hypothetical full task before the actual calls.
    return cfg


def release_task_envelope(cfg, task_scope):
    return None
