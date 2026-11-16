import hashlib
import json
import sqlite3
import time

import pytest

from industrial_agent.recovery_scope_fence import require_recovered_scope, require_recovered_task
from industrial_agent.spending import SpendingBlocked


def test_unrecovered_request_identities_allow_only_exact_frozen_scope(tmp_path):
    db = sqlite3.connect(':memory:')
    cfg = {'batch_id': 'b'}
    request = {'model': 'glm-5.3', 'purpose': 'teacher', 'request_scope': 'new-run', 'task_scope': 'new-task'}
    require_recovered_scope(db, cfg, **request)  # Unaffected normal ledgers.
    db.execute('CREATE TABLE recovery_gaps (name TEXT PRIMARY KEY,detail TEXT)')
    db.execute('INSERT INTO recovery_gaps VALUES (?,?)', ('request_identities', 'not reconstructed'))
    db.execute('CREATE TABLE receipt_hashes (filename TEXT PRIMARY KEY,sha256 TEXT)')
    db.execute('INSERT INTO receipt_hashes VALUES (?,?)', ('old_reserved.json', 'digest'))
    db.execute('CREATE TABLE reservations (id TEXT PRIMARY KEY,batch TEXT,reserved INTEGER,actual INTEGER,status TEXT)')
    db.execute('INSERT INTO reservations VALUES (?,?,?,?,?)', ('old', 'b', 100, 20, 'http_200'))
    with pytest.raises(SpendingBlocked, match='unknown historical'):
        require_recovered_scope(db, cfg, **request)
    policy = {'status': 'accepted_for_exact_new_pilot', 'old_identities_complete': False,
              'historical_replay_permitted': False, 'allowed_models': ['glm-5.3', 'glm-5.3-flash'],
              'batch': 'b', 'expires_unix': int(time.time()) + 3600, 'allowed_exact_scopes': [request],
              'historical_receipt_set_sha256': hashlib.sha256(b'old_reserved.json digest').hexdigest(),
              'historical_reservation_rows_sha256': hashlib.sha256(json.dumps([['old', 'b', 100, 20, 'http_200']], separators=(',', ':')).encode()).hexdigest()}
    path = tmp_path / 'policy.json'; path.write_text(json.dumps(policy))
    cfg['recovered_scope_policy'] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    require_recovered_task(db, cfg, 'new-task')
    require_recovered_scope(db, cfg, **request)
    with pytest.raises(SpendingBlocked, match='task outside'):
        require_recovered_task(db, cfg, 'old-task')
    with pytest.raises(SpendingBlocked, match='outside recovered-ledger GLM pilot'):
        require_recovered_scope(db, cfg, **{**request, 'model': 'deepseek-flash'})
    with pytest.raises(SpendingBlocked, match='outside exact'):
        require_recovered_scope(db, cfg, **{**request, 'request_scope': 'old-run'})
    db.execute('DELETE FROM reservations WHERE id=?', ('old',))
    with pytest.raises(SpendingBlocked, match='historical snapshot mismatch'):
        require_recovered_scope(db, cfg, **request)
    db.execute('INSERT INTO reservations VALUES (?,?,?,?,?)', ('old', 'b', 100, 20, 'http_200'))
    path.write_text('{}')
    with pytest.raises(SpendingBlocked, match='unknown historical'):
        require_recovered_scope(db, cfg, **request)
    db.close()
