"""Cross-process paid-request reservation; never reset old spend on restart.

SQLite stays local. Append-only reservation receipts are copied to private
storage before a network call. Loss of the local ledger fails closed.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import uuid


class SpendingBlocked(RuntimeError):pass


def control():
    path=Path(os.getenv('INDUSTRIAL_API_SPENDING_CONTROL','/opt/data/private/industrial-persistent/api_spending_control.json'))
    if not path.exists():raise SpendingBlocked('missing explicit project API spending control')
    data=json.loads(path.read_text())
    if data.get('paid_api_enabled') is not True:raise SpendingBlocked('paid API calls paused by project spending control')
    for name in ('batch_token_limit','max_calls','max_input_bytes','max_output_tokens'):
        if type(data.get(name)) is not int or data[name]<=0:raise SpendingBlocked('invalid positive spending limit: '+name)
    if type(data.get('max_inflight',1)) is not int or data.get('max_inflight',1)<=0:
        raise SpendingBlocked('invalid inflight spending limit')
    if 'output_utilization_pause_ratio' in data:
        raise SpendingBlocked('obsolete output utilization pause setting; migrate to warning-only policy')
    ratio=data.get('output_utilization_warning_ratio',0.9)
    if type(ratio) not in (int,float) or not 0<ratio<=1:raise SpendingBlocked('invalid output utilization warning ratio')
    return data


def require_task_envelope(budget, tasks=1, *, task_scope=None):
    """Atomically admit one complete task; parallel tasks cannot split its funds."""
    cfg=control()
    if not cfg.get('complete_task_envelope_required',False):return cfg
    calls=tasks*budget['limits']['api_calls'];tokens=tasks*budget['limits']['input_plus_output_tokens']
    if task_scope is None:raise SpendingBlocked('complete task envelope requires stable task scope')
    ledger=Path(cfg['ledger_path']);journal=Path(cfg['receipt_directory'])
    if str(ledger.resolve()).startswith('/opt/data/private/'):raise SpendingBlocked('active spending ledger must remain local')
    if not ledger.exists() and journal.exists() and any(journal.glob('*.json')):
        raise SpendingBlocked('local spend ledger lost; reconcile durable receipts before admitting a task')
    # A static mismatch must not create an empty ledger that could hide loss.
    if calls>cfg['max_calls'] or tokens>cfg['batch_token_limit']:
        raise SpendingBlocked('batch cannot cover the complete planned task envelope; calibrate/rebudget before any paid work')
    ledger.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(ledger,timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS reservations (id TEXT PRIMARY KEY,batch TEXT,reserved INTEGER,actual INTEGER,status TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS task_envelopes (batch TEXT PRIMARY KEY,scope TEXT,status TEXT)')
        db.execute('BEGIN IMMEDIATE')
        from .recovery_scope_fence import require_recovered_task
        require_recovered_task(db,cfg,task_scope)
        owner=db.execute('SELECT scope,status FROM task_envelopes WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if owner and owner[1]!='released':
            if owner!=(task_scope,'active'):raise SpendingBlocked('another task or unreconciled task envelope owns this batch')
            return cfg
        count,used=db.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(actual,reserved)),0) FROM reservations WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if count+calls>cfg['max_calls'] or used+tokens>cfg['batch_token_limit']:
            raise SpendingBlocked('remaining batch cannot cover the complete planned task envelope')
        db.execute('INSERT OR REPLACE INTO task_envelopes VALUES (?,?,?)',(cfg['batch_id'],task_scope,'preparing'))
    identity='task_'+hashlib.sha256((cfg['batch_id']+task_scope).encode()).hexdigest()
    persist(journal,{'event':'owned','reservation_id':identity,'batch':cfg['batch_id'],
                     'task_scope':task_scope,'call_envelope':calls,'token_envelope':tokens,'time':time.time()})
    with sqlite3.connect(ledger,timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute("UPDATE task_envelopes SET status='active' WHERE batch=? AND scope=? AND status='preparing'",(cfg['batch_id'],task_scope))
    return cfg


def release_task_envelope(cfg, task_scope):
    if not cfg or not cfg.get('complete_task_envelope_required'):return
    identity='task_'+hashlib.sha256((cfg['batch_id']+task_scope).encode()).hexdigest()
    persist(Path(cfg['receipt_directory']),{'event':'released','reservation_id':identity,
            'batch':cfg['batch_id'],'task_scope':task_scope,'time':time.time()})
    with sqlite3.connect(cfg['ledger_path'],timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute("UPDATE task_envelopes SET status='released' WHERE batch=? AND scope=? AND status='active'",(cfg['batch_id'],task_scope))


def persist(directory,record):
    directory.mkdir(parents=True,exist_ok=True)
    name=record['reservation_id']+'_'+record['event']+'.json';target=directory/name
    raw=json.dumps(record,ensure_ascii=False,sort_keys=True).encode()
    with tempfile.NamedTemporaryFile(prefix='industrial_spend_',delete=False) as f:
        temp=Path(f.name);f.write(raw);f.flush();os.fsync(f.fileno())
    try:
        if target.exists():raise SpendingBlocked('spend receipt already exists; preserve it')
        subprocess.run(['cp','--',str(temp),str(target)],check=True)
        if hashlib.sha256(target.read_bytes()).digest()!=hashlib.sha256(raw).digest():raise SpendingBlocked('spend receipt readback mismatch')
    finally:temp.unlink(missing_ok=True)


def reserve(model,messages,options, *, purpose="unspecified", request_scope=None, task_scope=None):
    cfg=control();maximum=options.get('max_tokens')
    if model not in cfg.get("total_output_limit_validated_models",[]):
        raise SpendingBlocked("provider total reasoning/output cap has not been validated for this exact model; paid call blocked")
    if type(maximum) is not int or not 1<=maximum<=cfg['max_output_tokens']:
        raise SpendingBlocked('requested output exceeds explicit project cap; use the controlled protocol')
    if model not in cfg['allowed_models']:raise SpendingBlocked('model is not in the explicitly selected project model list')
    from .api_sizing import input_bytes as estimate_input
    from .api_calibration import require_calibration
    input_bytes=estimate_input(messages,options)
    if purpose=='judge' and cfg.get('generation_calibration_required'):
        from .judge_stages import stage_proof
        if not stage_proof(cfg,'review'):raise SpendingBlocked('Judge requires identity, structure and representative review stage evidence before ordinary calls')
    require_calibration(cfg,purpose,model,maximum,input_bytes)
    if input_bytes>cfg['max_input_bytes']:raise SpendingBlocked('input exceeds explicit project cap; compact/retrieve evidence before another request; no truncation performed')
    return _reserve_controlled(cfg,model,input_bytes,maximum,messages,options,
        purpose=purpose,request_scope=request_scope,task_scope=task_scope)


def _reserve_controlled(cfg,model,input_bytes,maximum,messages,options,*,purpose,request_scope,task_scope=None,probe=None):
    """Shared ledger transaction; callers must validate business or fixed probe authorization."""
    from . import account_quota,cash_budget
    cash_quote=cash_budget.quote(cfg,model,input_bytes,maximum)
    quota_quotes=account_quota.quote(cfg,model,input_bytes,maximum,purpose=purpose)
    amount=input_bytes+maximum;ledger=Path(cfg['ledger_path']);journal=Path(cfg['receipt_directory'])
    if str(ledger.resolve()).startswith('/opt/data/private/'):raise SpendingBlocked('active SQLite spending ledger must remain on local block storage')
    if not ledger.exists() and journal.exists() and any(journal.glob('*.json')):
        raise SpendingBlocked('local spend ledger lost; reconcile durable receipts before resuming, never reset spend')
    ledger.parent.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(ledger,timeout=30,isolation_level=None)
    try:
        connection.execute('PRAGMA synchronous=FULL')
        connection.execute('CREATE TABLE IF NOT EXISTS reservations (id TEXT PRIMARY KEY,batch TEXT,reserved INTEGER,actual INTEGER,status TEXT)')
        connection.execute('CREATE TABLE IF NOT EXISTS halted_batches (batch TEXT PRIMARY KEY,reason TEXT)')
        connection.execute('CREATE TABLE IF NOT EXISTS request_identities (batch TEXT,scope TEXT,identity TEXT,reservation_id TEXT,PRIMARY KEY(batch,scope,identity))')
        connection.execute('CREATE TABLE IF NOT EXISTS task_envelopes (batch TEXT PRIMARY KEY,scope TEXT,status TEXT)')
        connection.execute('BEGIN IMMEDIATE')
        from .recovery_scope_fence import require_recovered_scope
        require_recovered_scope(connection,cfg,model=model,purpose=purpose,
                                request_scope=request_scope,task_scope=task_scope)
        from .spending_reconciliation import require_financial_clearance,require_key_rotation_probe,require_calibration_batch,require_judge_stage_probe
        bounded_protocol=None
        if probe is not None and probe.get('source_bound_judge_authorization'):
            from .source_bound_judge_20261114 import require_review
            bounded_protocol=require_review(connection,cfg,probe,model,maximum,input_bytes,purpose,request_scope,options)
        elif probe is not None and probe.get('judge_protocol_authorization'):
            from .judge_protocol_validation import require_campaign
            bounded_protocol=require_campaign(connection,cfg,probe,model,maximum,input_bytes,purpose,request_scope,options)
        elif probe is not None and probe.get('judge_stage_authorization'):
            require_judge_stage_probe(connection,cfg,probe,model,maximum,input_bytes,purpose,request_scope)
        elif probe is not None and probe.get('calibration_authorization'):
            require_calibration_batch(connection,cfg,probe,model,maximum,input_bytes,purpose,request_scope)
        elif probe is not None and probe.get('retained_legacy_authorization'):
            require_key_rotation_probe(connection,cfg,probe,model,maximum,input_bytes,purpose,request_scope)
        else:require_financial_clearance(connection,cfg)
        owner=connection.execute('SELECT scope,status FROM task_envelopes WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if cfg.get('complete_task_envelope_required') and purpose!='judge' and probe is None and (not task_scope or owner!=(task_scope,'active')):
            raise SpendingBlocked('online API request has no admitted complete task envelope')
        if owner and owner[1]!='released' and owner!=(task_scope,'active'):
            raise SpendingBlocked('another task envelope owns this batch; standalone jobs cannot consume its budget')
        inflight=connection.execute("SELECT COUNT(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]
        if inflight>=cfg.get('max_inflight',1):raise SpendingBlocked('inflight request or unreconciled reservation exists; no parallel paid request sent')
        identity=None
        if request_scope is not None:
            stable={k:v for k,v in options.items() if k not in {'max_tokens','messages'}}
            identity=hashlib.sha256(json.dumps([model,messages,stable,purpose],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            if connection.execute('SELECT 1 FROM request_identities WHERE batch=? AND scope=? AND identity=?',(cfg['batch_id'],request_scope,identity)).fetchone():
                raise SpendingBlocked('duplicate logical request already attempted; no blind retry or output escalation')
        count,used=connection.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(actual,reserved)),0) FROM reservations WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if count>=cfg['max_calls'] or used+amount>cfg['batch_token_limit']:
            raise SpendingBlocked('project batch call/token reservation limit reached; no request sent')
        rid=uuid.uuid4().hex
        if probe is not None:
            connection.execute('CREATE TABLE IF NOT EXISTS contract_probe_attempts (plan TEXT,case_id TEXT,reservation_id TEXT,PRIMARY KEY(plan,case_id))')
            prior=connection.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(r.actual,r.reserved)),0) FROM contract_probe_attempts p JOIN reservations r ON r.id=p.reservation_id WHERE p.plan=?',(probe['plan_sha256'],)).fetchone()
            if prior[0]>=probe['max_calls'] or prior[1]+amount>probe['reservation_limit']:
                raise SpendingBlocked('explicit contract probe allowance exhausted; no request sent')
            if connection.execute('SELECT 1 FROM contract_probe_attempts WHERE plan=? AND case_id=?',(probe['plan_sha256'],probe['case_id'])).fetchone():
                raise SpendingBlocked('contract probe already attempted; no automatic replay')
            connection.execute('INSERT INTO contract_probe_attempts VALUES (?,?,?)',(probe['plan_sha256'],probe['case_id'],rid))
        account_quota.reserve(connection,rid,quota_quotes)
        cash_quote=cash_budget.attach_reviewed_resumption(connection,cfg,cash_quote,probe,options)
        if bounded_protocol is not None:
            if cash_quote is None:raise SpendingBlocked('v2 campaign must use cash allowance')
            cash_quote={**cash_quote,'bounded_protocol':bounded_protocol}
        cash_budget.reserve(connection,rid,cash_quote)
        connection.execute('INSERT INTO reservations VALUES (?,?,?,NULL,?)',(rid,cfg['batch_id'],amount,'reserved'))
        if identity is not None:
            connection.execute('INSERT INTO request_identities VALUES (?,?,?,?)',(cfg['batch_id'],request_scope,identity,rid))
        connection.commit()
    except BaseException:
        connection.rollback();raise
    finally:connection.close()
    receipt={'event':'reserved','reservation_id':rid,'batch':cfg['batch_id'],'model':model,'reserved_tokens':amount,
             'input_bytes_with_overhead':input_bytes,'max_output_tokens':maximum,'purpose':purpose,
             'account_point_reservations':quota_quotes,'cash_reservation':cash_quote,'time':time.time()}
    persist(journal,receipt)
    return {'id':rid,'config':cfg,'reserved_tokens':amount,'max_output_tokens':maximum,'account_quota_quotes':quota_quotes,'cash_quote':cash_quote}


def settle(reservation,usage,http_status, *, failure_reason=None):
    cfg=reservation['config'];rid=reservation['id'];actual=usage.get('total_tokens') if usage else None
    if actual is not None and (type(actual) is not int or actual<0):actual=None
    status='http_'+str(http_status) if http_status is not None else 'unknown_response'
    reason=failure_reason
    if http_status!=200:reason=reason or status
    if actual is None:reason=reason or 'unknown_usage_requires_reconciliation'
    if actual is not None and actual>reservation['reserved_tokens']:reason='provider_usage_exceeded_reservation'
    if usage and usage.get('completion_tokens',0)>reservation['max_output_tokens']:reason='provider_completion_exceeded_output_cap'
    with sqlite3.connect(cfg['ledger_path'],timeout=30) as connection:
        connection.execute('PRAGMA synchronous=FULL')
        changed=connection.execute("UPDATE reservations SET actual=?,status='settling' WHERE id=? AND status='reserved'",(actual,rid)).rowcount
        if changed!=1:raise SpendingBlocked('reservation already settled or missing; reconcile without overwriting charges')
        from . import account_quota,cash_budget
        cash_result=cash_budget.settle(connection,rid,reservation.get('cash_quote'),usage,reason)
        if cash_result and cash_result['halt_reason']:reason=cash_result['halt_reason']
        point_results=account_quota.settle(connection,rid,reservation.get('account_quota_quotes',[]),usage)
        if any(q['actual_micro'] is not None and q['actual_micro']>q['reserved_micro'] for q in point_results):
            reason='reported_points_exceeded_reservation'
        if reason:
            connection.execute('INSERT OR IGNORE INTO halted_batches VALUES (?,?)',(cfg['batch_id'],reason))
            from .spending_reconciliation import table_exists
            if table_exists(connection,'batch_halt_resolutions'):
                connection.execute("UPDATE batch_halt_resolutions SET status='invalidated' WHERE batch=?",(cfg['batch_id'],))
    # Leave 'settling' until the durable receipt is verified. A crash or NFS error
    # keeps the shared inflight slot occupied and prevents another paid request.
    persist(Path(cfg['receipt_directory']),{'event':'settled','reservation_id':rid,'batch':cfg['batch_id'],
            'reported_tokens':actual,'unknown_usage_keeps_reservation':actual is None,'http_status':http_status,
            'halt_reason':reason,'account_point_usage':point_results,'cash_usage':cash_result,'time':time.time()})
    with sqlite3.connect(cfg['ledger_path'],timeout=30) as connection:
        connection.execute('PRAGMA synchronous=FULL')
        connection.execute("UPDATE reservations SET status=? WHERE id=? AND status='settling'",(status,rid))

    return {'halt_reason':reason,'cash_usage':cash_result}
