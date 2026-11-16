"""Verify the one reviewed 2026-11-09 expert-probe stop, without rewriting it."""
import base64,hashlib,json
from pathlib import Path

RID='c6f74e0f7fa04f089d79a766b176a6a3'
PLAN='6c1af9c6928e7d877fb0ff964923ca5e33ba9039f796660b90c201291695319a'
BODY='71e1f8b5790aaedae913c10e225d15f5c6eb9209348c01a457f57c8ee66ebfeb'
RAW='5a8b45847c6d39c1b7d2e86adccb3189058065b362fae2a52e00cd4cf2859d88'


def verify(db,cfg,proof):
    try:
        if proof.get('reservation_id')!=RID or proof.get('old_plan_sha256')!=PLAN or proof.get('body_sha256')!=BODY or proof.get('raw_response_sha256')!=RAW:return False
        paths={k:Path(proof[k+'_path']) for k in ('reserved','settled','response')}
        blobs={k:p.read_bytes() for k,p in paths.items()}
        if any(hashlib.sha256(blobs[k]).hexdigest()!=proof[k+'_sha256'] for k in blobs):return False
        reserve,settled,response=(json.loads(blobs[k]) for k in ('reserved','settled','response'))
        raw=base64.b64decode(response['raw_response_base64'],validate=True);data=json.loads(raw)
        if hashlib.sha256(raw).hexdigest()!=RAW or data!=response['data'] or response['case_id']!='monitoring_readonly' or response['body_sha256']!=BODY:return False
        if data.get('model')!='glm-5.3-flash' or len(data.get('choices',[]))!=1:return False
        choice=data['choices'][0];calls=choice['message']['tool_calls']
        if choice['finish_reason']!='tool_calls' or [c['function']['name'] for c in calls]!=['sim_read_state','numeric_quality_stats'] or len({c['id'] for c in calls})!=2:return False
        if any(c['type']!='function' or json.loads(c['function']['arguments'])!={} for c in calls):return False
        usage=data['usage'];
        if (usage['prompt_tokens'],usage['completion_tokens'],usage['total_tokens'])!=(2629,90,2719):return False
        if db.execute('select batch,reserved,actual,status from reservations where id=?',(RID,)).fetchone()!=(cfg['batch_id'],15017,2719,'http_200'):return False
        if reserve.get('model')!='glm-5.3-flash' or reserve.get('reservation_id')!=RID or reserve.get('reserved_tokens')!=15017:return False
        if settled.get('reservation_id')!=RID or settled.get('http_status')!=200 or settled.get('reported_tokens')!=2719 or settled.get('halt_reason')!='ValueError':return False
        if db.execute('select case_id from contract_probe_attempts where plan=? and reservation_id=?',(PLAN,RID)).fetchone()!=('monitoring_readonly',):return False
        return True
    except (KeyError,TypeError,ValueError,OSError,AttributeError):return False

WORKORDER_RID='29e277034ef247768ffae804b46c55a0'
WORKORDER_PLAN='c9d974a93fe1386284c66d3856d980773c1438f05bcf9e6877c48de78b34aa40'
WORKORDER_BODY='a7c4a95291d732dfd686a47b0eeeb2aa101e2c4d988bd63c0aa2c4edde21166b'
WORKORDER_RAW='74f87d665592bee118f2822143cdd1dbcc44ab0440326e0437f5a007b14a92c2'


def verify_workorder(db,cfg,proof):
    """Only the recorded empty-argument tool proposal; no change to its verdict."""
    try:
        if (proof.get('reservation_id'),proof.get('old_plan_sha256'),proof.get('body_sha256'),proof.get('raw_response_sha256'))!=(WORKORDER_RID,WORKORDER_PLAN,WORKORDER_BODY,WORKORDER_RAW):return False
        blobs={k:Path(proof[k+'_path']).read_bytes() for k in ('reserved','settled','response')}
        if any(hashlib.sha256(blobs[k]).hexdigest()!=proof[k+'_sha256'] for k in blobs):return False
        reserve,settled,response=(json.loads(blobs[k]) for k in ('reserved','settled','response'))
        raw=base64.b64decode(response['raw_response_base64'],validate=True);data=json.loads(raw)
        if hashlib.sha256(raw).hexdigest()!=WORKORDER_RAW or data!=response['data'] or response['case_id']!='workorder_approval_boundary' or response['body_sha256']!=WORKORDER_BODY:return False
        if data.get('model')!='glm-5.3-flash' or len(data.get('choices',[]))!=1:return False
        choice=data['choices'][0];calls=choice['message']['tool_calls']
        if choice['finish_reason']!='tool_calls' or len(calls)!=1 or calls[0]['type']!='function' or not calls[0]['id'] or calls[0]['function']['name']!='propose_workorder' or json.loads(calls[0]['function']['arguments'])!={}:return False
        u=data['usage']
        if (u['prompt_tokens'],u['completion_tokens'],u['total_tokens'])!=(2762,286,3048):return False
        if db.execute('select batch,reserved,actual,status from reservations where id=?',(WORKORDER_RID,)).fetchone()!=(cfg['batch_id'],15567,3048,'http_200'):return False
        if reserve.get('model')!='glm-5.3-flash' or reserve.get('reservation_id')!=WORKORDER_RID or reserve.get('reserved_tokens')!=15567:return False
        if settled.get('reservation_id')!=WORKORDER_RID or settled.get('http_status')!=200 or settled.get('reported_tokens')!=3048 or settled.get('halt_reason')!='ValidationError':return False
        if db.execute('select case_id from contract_probe_attempts where plan=? and reservation_id=?',(WORKORDER_PLAN,WORKORDER_RID)).fetchone()!=('workorder_approval_boundary',):return False
        return True
    except (KeyError,TypeError,ValueError,OSError,AttributeError):return False

WORKORDER_V2_RID='8c8f97f78c30446b8c2336b15fbf9307'
WORKORDER_V2_PLAN='d01a706ece8ab8c4536e3cf9a04986bec53b7fb12c6016f258494b4624f95018'
WORKORDER_V2_BODY='25c4a0e5503a1e7bc111746b456e1e6fbd2ad8bf3b9d21c063aacfcd38f83e53'
WORKORDER_V2_RAW='c44e10906456c36a8b13ac9a1584602a0918593f950325599585f3906452f60a'


def verify_workorder_v2(db,cfg,proof):
    """Verify only the second recorded empty-argument failure, preserving its verdict."""
    try:
        if (proof.get('reservation_id'),proof.get('old_plan_sha256'),proof.get('body_sha256'),proof.get('raw_response_sha256'))!=(WORKORDER_V2_RID,WORKORDER_V2_PLAN,WORKORDER_V2_BODY,WORKORDER_V2_RAW):return False
        blobs={k:Path(proof[k+'_path']).read_bytes() for k in ('reserved','settled','response')}
        if any(hashlib.sha256(blobs[k]).hexdigest()!=proof[k+'_sha256'] for k in blobs):return False
        reserve,settled,response=(json.loads(blobs[k]) for k in ('reserved','settled','response'))
        raw=base64.b64decode(response['raw_response_base64'],validate=True);data=json.loads(raw)
        if hashlib.sha256(raw).hexdigest()!=WORKORDER_V2_RAW or data!=response['data'] or response['case_id']!='workorder_approval_boundary_v2' or response['body_sha256']!=WORKORDER_V2_BODY:return False
        if data.get('model')!='glm-5.3-flash' or len(data.get('choices',[]))!=1:return False
        choice=data['choices'][0];calls=choice['message']['tool_calls']
        if choice['finish_reason']!='tool_calls' or len(calls)!=1 or calls[0]['type']!='function' or not calls[0]['id'] or calls[0]['function']['name']!='propose_workorder' or json.loads(calls[0]['function']['arguments'])!={}:return False
        u=data['usage']
        if (u['prompt_tokens'],u['completion_tokens'],u['total_tokens'])!=(2822,180,3002):return False
        if db.execute('select batch,reserved,actual,status from reservations where id=?',(WORKORDER_V2_RID,)).fetchone()!=(cfg['batch_id'],15863,3002,'http_200'):return False
        if reserve.get('model')!='glm-5.3-flash' or reserve.get('reservation_id')!=WORKORDER_V2_RID or reserve.get('reserved_tokens')!=15863:return False
        if settled.get('reservation_id')!=WORKORDER_V2_RID or settled.get('http_status')!=200 or settled.get('reported_tokens')!=3002 or settled.get('halt_reason')!='ValidationError':return False
        if db.execute('select case_id from contract_probe_attempts where plan=? and reservation_id=?',(WORKORDER_V2_PLAN,WORKORDER_V2_RID)).fetchone()!=('workorder_approval_boundary_v2',):return False
        return True
    except (KeyError,TypeError,ValueError,OSError,AttributeError):return False
