"""Deny unknown historical request identities outside an exact new pilot scope."""
import hashlib
import json
from pathlib import Path
import time

from .spending import SpendingBlocked


def _policy_if_needed(db, cfg):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_gaps'").fetchone()
    if not exists:
        return None
    if not db.execute("SELECT 1 FROM recovery_gaps WHERE name='request_identities'").fetchone():
        return None
    entry = cfg.get('recovered_scope_policy') or {}
    try:
        raw = Path(entry['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('policy digest mismatch')
        policy = json.loads(raw)
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise SpendingBlocked('recovered ledger has unknown historical request identities; no new scope authorized') from error
    models=policy.get('allowed_models')
    ordinary=models in (['glm-5.3', 'glm-5.3-flash'], ['glm-5.3-flash'])
    offline=(models==['deepseek-flash']
             and policy.get('scope_kind')=='source_bound_semantic_review_v1'
             and len(policy.get('allowed_exact_scopes',[]))==1
             and all(s.get('model')=='deepseek-flash'
                     and s.get('purpose')=='source_bound_semantic_review_20261114'
                     and s.get('task_scope') is None
                     for s in policy['allowed_exact_scopes']))
    if (policy.get('status') != 'accepted_for_exact_new_pilot'
            or policy.get('old_identities_complete') is not False
            or policy.get('historical_replay_permitted') is not False
            or not (ordinary or offline)
            or policy.get('batch') != cfg['batch_id']
            or not isinstance(policy.get('expires_unix'), int)
            or time.time() >= policy['expires_unix']):
        raise SpendingBlocked('recovered ledger pilot scope invalid or expired')
    try:
        receipts = db.execute('SELECT filename,sha256 FROM receipt_hashes ORDER BY filename').fetchall()
        receipt_digest = hashlib.sha256('\n'.join(name+' '+digest for name,digest in receipts).encode()).hexdigest()
        old_ids = sorted(name[:-len('_reserved.json')] for name, _ in receipts if name.endswith('_reserved.json'))
        if not old_ids or len(old_ids) != len(set(old_ids)):
            raise ValueError('invalid historical receipt set')
        old_rows = []
        for rid in old_ids:
            row = db.execute('SELECT id,batch,reserved,actual,status FROM reservations WHERE id=?',(rid,)).fetchone()
            if row is None:
                raise ValueError('historical reservation missing')
            old_rows.append(list(row))
        row_digest = hashlib.sha256(json.dumps(old_rows,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        if (policy.get('historical_receipt_set_sha256') != receipt_digest
                or policy.get('historical_reservation_rows_sha256') != row_digest):
            raise ValueError('historical accounting snapshot mismatch')
    except Exception as error:
        # The underlying receipt/SQLite details remain available in the
        # isolated recovery report; no network request may pass this fence.
        raise SpendingBlocked('recovered ledger historical snapshot mismatch') from error
    return policy


def require_recovered_task(db, cfg, task_scope):
    policy = _policy_if_needed(db, cfg)
    if policy is not None and task_scope not in {x.get('task_scope') for x in policy.get('allowed_exact_scopes', [])}:
        raise SpendingBlocked('task outside exact recovered-ledger pilot scope')


def require_recovered_scope(db, cfg, *, model, purpose, request_scope, task_scope):
    policy = _policy_if_needed(db, cfg)
    if policy is None:
        return
    if model not in policy['allowed_models']:
        raise SpendingBlocked('model outside recovered-ledger GLM pilot')
    requested = {'model': model, 'purpose': purpose, 'request_scope': request_scope, 'task_scope': task_scope}
    if requested not in policy.get('allowed_exact_scopes', []):
        raise SpendingBlocked('request outside exact recovered-ledger pilot scope')
