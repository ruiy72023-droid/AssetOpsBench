"""Explicit same-allowance increase with durable, fail-closed migration."""
import hashlib,json,os,sqlite3,tempfile,time,uuid
from pathlib import Path
from .spending import SpendingBlocked,persist


def digest(raw):return hashlib.sha256(raw).hexdigest()
def policy_sha(policy):return digest(json.dumps(policy,sort_keys=True).encode())


def increase(control_path,*,new_limit_micro,expected_control_sha256,authorization_reference,new_expires_unix=None):
    path=Path(control_path);raw=path.read_bytes()
    if digest(raw)!=expected_control_sha256:raise SpendingBlocked('control changed; re-review')
    cfg=json.loads(raw);policy=cfg.get('cash_budget') or {};aid=policy.get('id');old_limit=policy.get('limit_micro_cny')
    if (cfg.get('paid_api_enabled') is not False or not isinstance(authorization_reference,str) or not authorization_reference.strip()
        or not aid or type(old_limit) is not int or type(new_limit_micro) is not int or new_limit_micro<=old_limit):
        raise SpendingBlocked('requires explicit increase while ordinary paid calls remain paused')
    ledger=Path(cfg['ledger_path']);journal=Path(cfg['receipt_directory'])
    if not ledger.is_file():raise SpendingBlocked('original ledger missing; no reset permitted')
    newpolicy={**policy,'limit_micro_cny':new_limit_micro}
    if new_expires_unix is not None:
        if (type(new_expires_unix) is not int or new_expires_unix<=time.time()
                or type(policy.get('expires_unix')) is not int or new_expires_unix<=policy['expires_unix']):
            raise SpendingBlocked('renewal requires a later future expiration')
        newpolicy.update(expires_unix=new_expires_unix,authorization_reference=authorization_reference)
    updated={**cfg,'cash_budget':newpolicy}
    newraw=(json.dumps(updated,ensure_ascii=False,indent=2)+'\n').encode();old_sha=policy_sha(policy);new_sha=policy_sha(newpolicy)
    mid='cash_increase_'+uuid.uuid4().hex
    with sqlite3.connect(ledger,timeout=30,isolation_level=None) as db:
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('CREATE TABLE IF NOT EXISTS cash_budget_migrations (migration_id TEXT PRIMARY KEY,allowance TEXT,old_limit INTEGER,new_limit INTEGER,old_policy_sha TEXT,new_policy_sha TEXT,status TEXT,receipt_path TEXT,receipt_sha TEXT)')
            if db.execute("SELECT 1 FROM cash_budget_migrations WHERE allowance=? AND status!='active'",(aid,)).fetchone():raise SpendingBlocked('previous cash migration incomplete')
            if db.execute("SELECT 1 FROM reservations WHERE status IN ('reserved','settling')").fetchone():raise SpendingBlocked('inflight or unsettled request blocks increase')
            if digest(path.read_bytes())!=expected_control_sha256:raise SpendingBlocked('control changed during review')
            if db.execute('SELECT limit_micro,policy_sha FROM cash_allowances WHERE id=?',(aid,)).fetchone()!=(old_limit,old_sha):raise SpendingBlocked('old allowance policy or ledger mismatch')
            rows=db.execute('SELECT reservation_id,reserved_micro,usage_upper_micro FROM cash_reservations WHERE allowance=? ORDER BY reservation_id',(aid,)).fetchall()
            if any(used is None for _,_,used in rows):raise SpendingBlocked('unknown cash usage must be reconciled before increasing')
            known_ids={rid for rid,_,_ in rows}
            for saved_path in journal.glob('*_reserved.json'):
                try:saved=json.loads(saved_path.read_text())
                except (OSError,ValueError) as error:raise SpendingBlocked('durable reservation receipt unreadable') from error
                if (saved.get('cash_reservation') or {}).get('id')==aid and saved.get('reservation_id') not in known_ids:
                    raise SpendingBlocked('durable cash receipt missing from ledger; stale restore cannot reset spend')
            for rid,reserved,used in rows:
                rp=journal/(rid+'_reserved.json');sp=journal/(rid+'_settled.json')
                try:r=json.loads(rp.read_text());s=json.loads(sp.read_text())
                except (OSError,ValueError) as error:raise SpendingBlocked('original cash receipt missing') from error
                if (r.get('reservation_id')!=rid or s.get('reservation_id')!=rid or (r.get('cash_reservation') or {}).get('id')!=aid
                    or (r.get('cash_reservation') or {}).get('reserved_micro_cny')!=reserved
                    or (s.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny')!=used):raise SpendingBlocked('cash receipt/ledger mismatch')
            used=sum(x[2] for x in rows)
            if used>old_limit:raise SpendingBlocked('old cash usage exceeds original allowance')
            prepared={'event':'cash_allowance_increase_prepared','reservation_id':mid,'allowance':aid,'authorization_reference':authorization_reference,
                'old_limit_micro':old_limit,'new_limit_micro':new_limit_micro,'old_policy_sha256':old_sha,'new_policy_sha256':new_sha,
                'old_control_sha256':expected_control_sha256,'new_control_sha256':digest(newraw),'retained_usage_upper_micro':used,
                'retained_cash_reservation_count':len(rows),'old_ledger_reset':False,'cash_halt_cleared':False,'ordinary_paid_enabled':False,'time':time.time()}
            persist(journal,prepared)
            db.execute('INSERT INTO cash_budget_migrations VALUES (?,?,?,?,?,?,?,?,?)',(mid,aid,old_limit,new_limit_micro,old_sha,new_sha,'preparing',None,None));db.commit()
        except BaseException:db.rollback();raise
    # A crash in any subsequent step leaves a pending migration and fails closed.
    with sqlite3.connect(ledger,timeout=30,isolation_level=None) as db:
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:
            if digest(path.read_bytes())!=expected_control_sha256 or db.execute('SELECT limit_micro,policy_sha FROM cash_allowances WHERE id=?',(aid,)).fetchone()!=(old_limit,old_sha):raise SpendingBlocked('cash state changed during migration')
            mode=path.stat().st_mode&0o777
            with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.cash_control_',delete=False) as f:
                tmp=Path(f.name);os.fchmod(f.fileno(),mode);f.write(newraw);f.flush();os.fsync(f.fileno())
            try:
                if digest(path.read_bytes())!=expected_control_sha256:raise SpendingBlocked('control changed before replace')
                os.replace(tmp,path)
            finally:tmp.unlink(missing_ok=True)
            if path.read_bytes()!=newraw:raise SpendingBlocked('cash control readback mismatch')
            if db.execute('UPDATE cash_allowances SET limit_micro=?,policy_sha=? WHERE id=? AND limit_micro=? AND policy_sha=?',(new_limit_micro,new_sha,aid,old_limit,old_sha)).rowcount!=1:raise SpendingBlocked('cash allowance changed concurrently')
            db.commit()
        except BaseException:db.rollback();raise
    activated={'event':'cash_allowance_increase_activated','reservation_id':mid,'allowance':aid,'old_limit_micro':old_limit,'new_limit_micro':new_limit_micro,
        'old_policy_sha256':old_sha,'new_policy_sha256':new_sha,'old_control_sha256':expected_control_sha256,'new_control_sha256':digest(newraw),
        'retained_usage_upper_micro':used,'retained_cash_reservation_count':len(rows),'old_ledger_reset':False,'cash_halt_cleared':False,'ordinary_paid_enabled':False,'time':time.time()}
    persist(journal,activated);receipt=journal/(mid+'_cash_allowance_increase_activated.json');receipt_sha=digest(receipt.read_bytes())
    with sqlite3.connect(ledger,timeout=30,isolation_level=None) as db:
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:
            if digest(path.read_bytes())!=digest(newraw) or db.execute('SELECT limit_micro,policy_sha FROM cash_allowances WHERE id=?',(aid,)).fetchone()!=(new_limit_micro,new_sha):raise SpendingBlocked('cash activation state mismatch')
            if db.execute("UPDATE cash_budget_migrations SET status='active',receipt_path=?,receipt_sha=? WHERE migration_id=? AND status='preparing'",(str(receipt),receipt_sha,mid)).rowcount!=1:raise SpendingBlocked('cash migration activation mismatch')
            db.commit()
        except BaseException:db.rollback();raise
    return {'migration_id':mid,'allowance':aid,'old_limit_micro':old_limit,'new_limit_micro':new_limit_micro,
        'old_expires_unix':policy.get('expires_unix'),'new_expires_unix':newpolicy.get('expires_unix'),
        'retained_usage_upper_micro':used,'remaining_after_retained_usage_micro':new_limit_micro-used,'retained_cash_reservation_count':len(rows),
        'old_control_sha256':expected_control_sha256,'new_control_sha256':digest(newraw),'activation_receipt':str(receipt),'activation_receipt_sha256':receipt_sha,
        'old_ledger_reset':False,'cash_halt_cleared':False,'ordinary_paid_enabled':False}
