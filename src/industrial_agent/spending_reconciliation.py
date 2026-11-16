"""Evidence-backed billing reconciliation without rewriting unknown token usage.

Only a confirmed-unbilled HTTP429 is supported. Original reservations, charges,
halt records and receipts remain immutable; budget units remain encumbered.
"""
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .spending import SpendingBlocked,persist


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True).encode()


def table_exists(db,name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None


def receipt(cfg,rid,event):
    path=Path(cfg['receipt_directory'])/(rid+'_'+event+'.json')
    return path,json.loads(path.read_text())


def verified_evidence(path,digest):
    try:
        raw=Path(path).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=digest:return None
        return json.loads(raw)
    except (OSError,ValueError,TypeError):return None


def cleared_unknown(db,cfg,rid):
    if not table_exists(db,'billing_reconciliations'):return False
    row=db.execute('SELECT batch,receipt_path,receipt_sha256,status FROM billing_reconciliations WHERE reservation_id=?',(rid,)).fetchone()
    if not row or row[3]!='active':return False
    data=verified_evidence(row[1],row[2])
    original=db.execute('SELECT batch,actual,status FROM reservations WHERE id=?',(rid,)).fetchone()
    if not isinstance(data,dict):return False
    directory=Path(row[1]).parent
    for event in ('reserved','settled'):
        try:raw=(directory/(rid+'_'+event+'.json')).read_bytes()
        except OSError:return False
        if hashlib.sha256(raw).hexdigest()!=data.get('original_'+event+'_sha256'):return False
    return bool(data and original and original==(row[0],None,'http_429')
        and data.get('reservation_id')==rid and data.get('batch')==row[0]
        and data.get('financial_disposition')=='confirmed_unbilled'
        and data.get('token_usage')=='unknown' and data.get('budget_reservation_released') is False
        and data.get('event')=='billing_reconciled'
        and data.get('source_kind')=='user_reported_platform_confirmation'
        and isinstance(data.get('confirmation'),str) and data['confirmation'].strip())


def cleared_halt(db,cfg,reason):
    if not table_exists(db,'batch_halt_resolutions'):return False
    row=db.execute('SELECT receipt_path,receipt_sha256,status FROM batch_halt_resolutions WHERE batch=?',(cfg['batch_id'],)).fetchone()
    if not row or row[2]!='active':return False
    data=verified_evidence(row[0],row[1])
    if not (isinstance(data,dict) and data.get('batch')==cfg['batch_id'] and data.get('original_halt_reason')==reason
            and data.get('event')=='halt_resolved' and isinstance(data.get('reservation_ids'),list)
            and data['reservation_ids']):return False
    if not all(isinstance(rid,str)
        and db.execute('SELECT batch FROM reservations WHERE id=?',(rid,)).fetchone()==(cfg['batch_id'],)
        and cleared_unknown(db,cfg,rid) for rid in data['reservation_ids']):return False
    known=data.get('known_validation_failure')
    if known is not None:
        from .known_validation_halt import verify
        if not isinstance(known,dict) or not verify(db,cfg,known):return False
    additional=data.get('additional_known_validation_failures',[])
    if not isinstance(additional,list) or len(additional)>2:return False
    if additional:
        from .known_validation_halt import verify_workorder,verify_workorder_v2
        if known is None or not verify_workorder(db,cfg,additional[0]):return False
        if len(additional)==2 and not verify_workorder_v2(db,cfg,additional[1]):return False
    roundtrip=data.get('known_roundtrip_json_failure')
    if roundtrip is not None:
        from .roundtrip_halt_20261110 import verify as verify_roundtrip
        if not isinstance(roundtrip,dict) or not verify_roundtrip(db,cfg,roundtrip):return False
    second=data.get('known_roundtrip_4096_json_failure')
    if second is not None:
        from .roundtrip_halt_4096_20261110 import verify as verify_roundtrip_4096
        if not isinstance(second,dict) or not verify_roundtrip_4096(db,cfg,second):return False
    boundary=data.get('known_boundary_output_failures',[])
    if not isinstance(boundary,list) or len(boundary)>8:return False
    if boundary:
        from .boundary_output_halt import verify as verify_boundary
        if not all(isinstance(item,dict) and verify_boundary(db,cfg,item) for item in boundary):return False
    return True


def require_financial_clearance(db,cfg):
    halt=db.execute('SELECT reason FROM halted_batches WHERE batch=?',(cfg['batch_id'],)).fetchone()
    if halt and not cleared_halt(db,cfg,halt[0]):
        raise SpendingBlocked('project batch halted after an access/billing error; reconcile before explicitly opening a new batch')
    for (rid,) in db.execute("SELECT id FROM reservations WHERE actual IS NULL AND status!='reserved'").fetchall():
        if not cleared_unknown(db,cfg,rid):
            raise SpendingBlocked('unreconciled unknown usage from prior requests blocks every batch')


def retained_429_snapshot(db,cfg):
    """Snapshot only closed 429s for a separately authorized one-call key test.

This neither reconciles charges nor releases any reservation/batch halt.
Unknown network outcomes, inflight requests and other failures cannot use it.
"""
    rows=db.execute('SELECT id,batch,reserved,actual,status FROM reservations ORDER BY id').fetchall()
    if not rows or any(batch!=cfg['batch_id'] or type(amount) is not int or amount<=0
                       or actual is not None or status!='http_429'
                       for rid,batch,amount,actual,status in rows):
        raise SpendingBlocked('one-call key test requires intact closed HTTP429 history only')
    halts=db.execute('SELECT batch,reason FROM halted_batches ORDER BY batch').fetchall()
    if len(halts)!=1 or halts[0][0]!=cfg['batch_id']:
        raise SpendingBlocked('unexpected halt history; key test cannot bypass it')
    receipts={}
    for rid,batch,amount,actual,status in rows:
        for event in ('reserved','settled'):
            try:path,data=receipt(cfg,rid,event)
            except (OSError,ValueError) as error:raise SpendingBlocked('missing legacy receipt; preserve and inspect it') from error
            if (data.get('reservation_id')!=rid or data.get('batch')!=batch or data.get('event')!=event
                    or event=='reserved' and data.get('reserved_tokens')!=amount
                    or event=='settled' and (data.get('http_status')!=429 or data.get('reported_tokens') is not None)):
                raise SpendingBlocked('legacy HTTP429 receipt mismatch')
            receipts[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    return {'policy':'one_key_rotation_probe_keep_legacy_reservations',
        'reservations':[list(row) for row in rows],'halts':[list(row) for row in halts],
        'receipt_sha256':receipts,'reserved_units_retained':sum(row[2] for row in rows)}


def require_key_rotation_probe(db,cfg,probe,model,maximum,input_bytes,purpose,request_scope):
    """One fixed newly authorized probe; ordinary financial gates stay closed."""
    from .api_config import MODELS
    proof=probe.get('retained_legacy_authorization',{})
    auth=verified_evidence(proof.get('path',''),proof.get('sha256',''))
    if (cfg.get('paid_api_enabled') is not False or cfg.get('max_inflight')!=1
            or purpose!='fixed_contract_probe' or probe.get('case_id')!='native_echo_experts'
            or model!=MODELS['experts'] or maximum!=2048 or input_bytes>4096
            or probe.get('max_calls')!=1
            or request_scope!='fixed_contract_probe:'+probe.get('plan_sha256','')
            or not isinstance(auth,dict) or auth.get('approved') is not True
            or auth.get('terminal_result') or type(auth.get('max_calls')) is not int or auth['max_calls']!=1
            or auth.get('plan_sha256')!=probe.get('plan_sha256')
            or type(auth.get('expires_unix')) is not int or time.time()>=auth['expires_unix']
            or type(auth.get('reservation_limit')) is not int
            or auth['reservation_limit']!=probe.get('reservation_limit')
            or auth['reservation_limit']!=input_bytes+maximum
            or not isinstance(auth.get('approval_reference'),str) or not auth['approval_reference'].strip()
            or auth.get('retained_legacy_halt')!=retained_429_snapshot(db,cfg)):
        raise SpendingBlocked('explicit one-call key-test authorization does not cover unchanged legacy holds')


def calibration_history_snapshot(db,cfg,*,allow_failed_diagnostics=False):
    """Closed known successes and HTTP429 holds; never release old charges."""
    rows=db.execute('SELECT id,batch,reserved,actual,status FROM reservations ORDER BY id').fetchall()
    receipts={}
    for rid,batch,amount,actual,status in rows:
        if (batch!=cfg['batch_id'] or not (status=='http_429' and actual is None
                or status=='http_200' and type(actual) is int and actual>=0)):
            raise SpendingBlocked('calibration history has inflight/unknown-network/other failures')
        reserved_path,reserved_data=receipt(cfg,rid,'reserved')
        allowed_failure=(allow_failed_diagnostics and reserved_data.get('purpose') in
                         ('fixed_contract_probe','fixed_calibration_probe','judge_stage_probe'))
        for event in ('reserved','settled'):
            try:path,data=receipt(cfg,rid,event)
            except (OSError,ValueError) as error:raise SpendingBlocked('calibration history receipt unavailable') from error
            if (data.get('reservation_id')!=rid or data.get('batch')!=batch or data.get('event')!=event
                    or event=='reserved' and data.get('reserved_tokens')!=amount
                    or event=='settled' and (data.get('reported_tokens')!=actual
                        or data.get('http_status')!=(429 if status=='http_429' else 200)
                        or status=='http_200' and data.get('halt_reason') is not None and not allowed_failure)):
                raise SpendingBlocked('calibration history receipt mismatch or prior failed response')
            receipts[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    return {'reservations':[list(r) for r in rows],'receipt_sha256':receipts,
            'halts':[list(r) for r in db.execute('SELECT batch,reason FROM halted_batches ORDER BY batch').fetchall()]}


def require_calibration_batch(db,cfg,probe,model,maximum,input_bytes,purpose,request_scope):
    raise SpendingBlocked('mixed calibration batch retired; use staged Judge diagnostics')


def require_judge_stage_probe(db,cfg,probe,model,maximum,input_bytes,purpose,request_scope):
    from .api_config import MODELS,endpoint_for_model
    proof=probe.get('judge_stage_authorization',{})
    auth=verified_evidence(proof.get('path',''),proof.get('sha256',''))
    stage=probe.get('case_id','').removeprefix('judge_')
    caps={'identity':2048,'structure':4096,'review':64000,'review_2':64000,'review_3':64000,'finish_v1':64000}
    caps.update({'sample_'+str(i):64000 for i in range(27)})
    from .config import load_budget
    expected_output=2048 if stage in ('identity','structure') else load_budget()[0]['generation']['judge_max_new_tokens']
    if (cfg.get('paid_api_enabled') is not False or cfg.get('max_inflight')!=1
            or purpose!='judge_stage_probe' or model!=MODELS['judge'] or maximum!=expected_output
            or stage not in caps or input_bytes>min(cfg['max_input_bytes'],caps.get(stage,0))
            or endpoint_for_model(model)!='https://api.deepseek.com/chat/completions'
            or probe.get('max_calls')!=1 or request_scope!='fixed_contract_probe:'+probe.get('plan_sha256','')
            or not isinstance(auth,dict) or auth.get('approved') is not True or auth.get('terminal_result')
            or type(auth.get('max_calls')) is not int or auth['max_calls']!=1
            or auth.get('plan_sha256')!=probe.get('plan_sha256')
            or auth.get('reservation_limit')!=input_bytes+maximum
            or auth.get('reservation_limit')!=probe.get('reservation_limit')
            or type(auth.get('expires_unix')) is not int or time.time()>=auth['expires_unix']
            or not auth.get('approval_reference')
            or auth.get('judge_history')!=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True)):
        raise SpendingBlocked('single staged Judge authorization or retained history mismatch')



def reconcile_unbilled_429(cfg,rid,confirmation):
    """Record user's platform no-charge confirmation; never infer zero tokens.

No request, paid flag, batch or limit is changed. A new finite request still
needs its own authorization and normal reservation. Crash states stay blocked.
"""
    if not isinstance(confirmation,str) or not confirmation.strip():raise SpendingBlocked('explicit platform no-charge confirmation required')
    ledger=Path(cfg['ledger_path'])
    if str(ledger.resolve()).startswith('/opt/data/private/'):raise SpendingBlocked('reconciliation ledger must remain local')
    if not ledger.exists():raise SpendingBlocked('missing original ledger; never create or reset it for reconciliation')
    rp,reserved=receipt(cfg,rid,'reserved');sp,settled=receipt(cfg,rid,'settled')
    if (reserved.get('event')!='reserved' or settled.get('event')!='settled'
            or reserved.get('reservation_id')!=rid or settled.get('reservation_id')!=rid
            or reserved.get('batch')!=cfg['batch_id'] or settled.get('batch')!=cfg['batch_id']
            or settled.get('http_status')!=429 or settled.get('reported_tokens') is not None):
        raise SpendingBlocked('original durable receipts do not match an unknown-usage HTTP429')
    event={'event':'billing_reconciled','reservation_id':rid,'batch':cfg['batch_id'],
        'financial_disposition':'confirmed_unbilled','token_usage':'unknown',
        'source_kind':'user_reported_platform_confirmation','confirmation':confirmation,
        'platform_record_id':None,'independent_platform_api_verification':False,
        'original_reserved_sha256':hashlib.sha256(rp.read_bytes()).hexdigest(),
        'original_settled_sha256':hashlib.sha256(sp.read_bytes()).hexdigest(),
        'budget_reservation_released':False,'time':time.time()}
    path=Path(cfg['receipt_directory'])/(rid+'_billing_reconciled.json')
    sha=hashlib.sha256(encoded(event)).hexdigest()
    resolution_id='halt_'+uuid.uuid4().hex
    resolution_path=Path(cfg['receipt_directory'])/(resolution_id+'_halt_resolved.json')
    with sqlite3.connect(ledger,timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS billing_reconciliations (reservation_id TEXT PRIMARY KEY,batch TEXT,receipt_path TEXT,receipt_sha256 TEXT,status TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS batch_halt_resolutions (batch TEXT PRIMARY KEY,receipt_path TEXT,receipt_sha256 TEXT,status TEXT)')
        db.execute('BEGIN IMMEDIATE')
        original=db.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?',(rid,)).fetchone()
        if original!=(cfg['batch_id'],reserved.get('reserved_tokens'),None,'http_429'):
            raise SpendingBlocked('only the original settled unknown HTTP429 can be reconciled')
        existing=db.execute('SELECT status FROM billing_reconciliations WHERE reservation_id=?',(rid,)).fetchone()
        if existing:
            if cleared_unknown(db,cfg,rid):return {'status':'already_reconciled','reservation_id':rid,'token_usage':'unknown'}
            raise SpendingBlocked('incomplete or corrupt reconciliation; preserve and inspect evidence')
        if db.execute("SELECT 1 FROM reservations WHERE status IN ('reserved','settling')").fetchone():
            raise SpendingBlocked('inflight or unsettled receipt prevents reconciliation')
        # This operation resolves exactly this one known failure, not other errors.
        other=db.execute("SELECT id FROM reservations WHERE batch=? AND status!='http_200' AND id!=?",(cfg['batch_id'],rid)).fetchall()
        if any(not cleared_unknown(db,cfg,old_id) for (old_id,) in other):
            raise SpendingBlocked('other batch failures require separate reconciliation')
        halt=db.execute('SELECT reason FROM halted_batches WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if not halt:raise SpendingBlocked('original halt record missing; preserve original state')
        prior_resolution=db.execute('SELECT receipt_path,receipt_sha256,status FROM batch_halt_resolutions WHERE batch=?',(cfg['batch_id'],)).fetchone()
        if prior_resolution and (prior_resolution[2]=='preparing' or verified_evidence(prior_resolution[0],prior_resolution[1]) is None):
            raise SpendingBlocked('previous halt resolution is incomplete or corrupt; preserve and inspect it')
        resolution={'event':'halt_resolved','reservation_id':resolution_id,'batch':cfg['batch_id'],
            'original_halt_reason':halt[0],'reservation_ids':[old_id for (old_id,) in other]+[rid],
            'basis':'user-reported platform confirmation of no charge; old failure retained',
            'previous_resolution_receipt':({'path':prior_resolution[0],'sha256':prior_resolution[1]} if prior_resolution else None),
            'reconciliation_receipt_sha256':sha,'automatic_paid_enable':False,'time':time.time()}
        resolution_sha=hashlib.sha256(encoded(resolution)).hexdigest()
        db.execute('INSERT INTO billing_reconciliations VALUES (?,?,?,?,?)',(rid,cfg['batch_id'],str(path),sha,'preparing'))
        db.execute("INSERT INTO batch_halt_resolutions VALUES (?,?,?,?) ON CONFLICT(batch) DO UPDATE SET receipt_path=excluded.receipt_path,receipt_sha256=excluded.receipt_sha256,status=excluded.status",(cfg['batch_id'],str(resolution_path),resolution_sha,'preparing'))
    persist(Path(cfg['receipt_directory']),event)
    persist(Path(cfg['receipt_directory']),resolution)
    if verified_evidence(path,sha)!=event or verified_evidence(resolution_path,resolution_sha)!=resolution:
        raise SpendingBlocked('reconciliation receipt readback mismatch')
    with sqlite3.connect(ledger,timeout=30) as db:
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT batch,reserved,actual,status FROM reservations WHERE id=?',(rid,)).fetchone()!=original:
            raise SpendingBlocked('original reservation changed during reconciliation')
        db.execute("UPDATE billing_reconciliations SET status='active' WHERE reservation_id=? AND status='preparing'",(rid,))
        db.execute("UPDATE batch_halt_resolutions SET status='active' WHERE batch=? AND status='preparing'",(cfg['batch_id'],))
    return {'status':'reconciled_confirmed_unbilled','reservation_id':rid,'token_usage':'unknown',
            'reserved_units_retained':original[1],'paid_api_enabled':cfg.get('paid_api_enabled'),
            'receipt':str(path),'receipt_sha256':sha,'source_kind':'user_reported_platform_confirmation'}
