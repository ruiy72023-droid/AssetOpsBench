"""Explicit, auditable shared-batch ceiling increase; preserve ledger and gates."""
import hashlib,json,os,sqlite3,tempfile,time,uuid
from pathlib import Path
from .spending import SpendingBlocked,persist


def increase(control_path,*,new_max_calls,new_token_limit,expected_sha256,authorization_reference):
    path=Path(control_path);raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise SpendingBlocked('control changed; re-review')
    cfg=json.loads(raw)
    if cfg.get('paid_api_enabled') is not False or not isinstance(authorization_reference,str) or not authorization_reference.strip():raise SpendingBlocked('requires user instruction and paused ordinary calls')
    if (type(new_max_calls) is not int or type(new_token_limit) is not int or new_max_calls<cfg['max_calls'] or new_token_limit<cfg['batch_token_limit']):raise SpendingBlocked('only explicit nondecreasing ceilings permitted')
    ledger=Path(cfg['ledger_path']);journal=Path(cfg['receipt_directory'])
    if not ledger.is_file():raise SpendingBlocked('existing ledger required; never reset historical spend')
    updated={**cfg,'max_calls':new_max_calls,'batch_token_limit':new_token_limit}
    newraw=(json.dumps(updated,ensure_ascii=False,indent=2)+'\n').encode();receipt_id='batch_ceiling_'+uuid.uuid4().hex
    with sqlite3.connect(ledger,timeout=30,isolation_level=None) as db:
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:
            if db.execute("SELECT 1 FROM reservations WHERE status IN ('reserved','settling')").fetchone():raise SpendingBlocked('inflight or unsettled request blocks ceiling change')
            if hashlib.sha256(path.read_bytes()).hexdigest()!=expected_sha256:raise SpendingBlocked('control changed during review')
            count,used=db.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(actual,reserved)),0) FROM reservations WHERE batch=?',(cfg['batch_id'],)).fetchone()
            if count>new_max_calls or used>new_token_limit:raise SpendingBlocked('new ceiling below retained usage')
            record={'event':'budget_increase_prepared','reservation_id':receipt_id,'batch':cfg['batch_id'],'authorization_reference':authorization_reference,
                'previous_control_sha256':expected_sha256,'new_control_sha256':hashlib.sha256(newraw).hexdigest(),
                'previous_max_calls':cfg['max_calls'],'new_max_calls':new_max_calls,'previous_token_limit':cfg['batch_token_limit'],'new_token_limit':new_token_limit,
                'retained_request_count':count,'retained_accounted_units':used,'ordinary_paid_enabled':False,'old_ledger_reset':False,'time':time.time()}
            persist(journal,record)
            mode=path.stat().st_mode&0o777
            with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.control_budget_',delete=False) as f:
                tmp=Path(f.name);os.fchmod(f.fileno(),mode);f.write(newraw);f.flush();os.fsync(f.fileno())
            try:
                if hashlib.sha256(path.read_bytes()).hexdigest()!=expected_sha256:raise SpendingBlocked('control changed before replace')
                os.replace(tmp,path)
            finally:tmp.unlink(missing_ok=True)
            if path.read_bytes()!=newraw:raise SpendingBlocked('new control failed readback; reconcile before proceeding')
            db.commit()
        except BaseException:
            db.rollback();raise
    persist(journal,{'event':'budget_increase_activated','reservation_id':receipt_id,'batch':cfg['batch_id'],
        'new_control_sha256':hashlib.sha256(newraw).hexdigest(),'retained_request_count':count,'retained_accounted_units':used,
        'old_ledger_reset':False,'ordinary_paid_enabled':False,'time':time.time()})
    return {'reservation_id':receipt_id,'before':{'max_calls':cfg['max_calls'],'batch_token_limit':cfg['batch_token_limit']},
        'after':{'max_calls':new_max_calls,'batch_token_limit':new_token_limit},'retained_request_count':count,'retained_accounted_units':used,
        'old_control_sha256':expected_sha256,'new_control_sha256':hashlib.sha256(newraw).hexdigest(),'old_ledger_reset':False,'ordinary_paid_enabled':False}
