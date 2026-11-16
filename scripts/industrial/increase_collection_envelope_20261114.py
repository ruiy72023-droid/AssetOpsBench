"""One source-bound project envelope increase, retaining every previous charge."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'artifacts/industrial/data_diversity_revision_20261113/collection_envelope_increase_20261114'
CONTROL=Path('/opt/data/private/industrial-persistent/api_spending_control.json')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(cfg):
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        assert not db.execute("select 1 from reservations where status in ('reserved','settling')").fetchone()
        assert not db.execute("select 1 from task_envelopes where status='active'").fetchone()
        tables={name:db.execute('select * from '+name+' order by 1').fetchall() for (name,) in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall()}
    receipts={str(path):sha(path) for path in Path(cfg['receipt_directory']).glob('*.json')}
    return {'tables':tables,'receipts':receipts}


def main():
    assert not OUT.exists(),'Do not repeat or refill this migration.'
    old=json.loads(CONTROL.read_text());assert old['paid_api_enabled'] is False
    assert old['batch_token_limit']==8000000 and old['max_calls']==1800
    before=snapshot(old);OUT.mkdir()
    (OUT/'control.before.json').write_bytes(CONTROL.read_bytes())
    with sqlite3.connect('file:'+old['ledger_path']+'?mode=ro',uri=True) as source,sqlite3.connect(OUT/'ledger.before.sqlite') as destination:source.backup(destination)
    updated={**old,'batch_token_limit':32000000,'max_calls':5000}
    authorization={'user_instruction':'按顺序完成新增场景、教师采集、数据验收和统一协议／4B技术验收，执行到运行dev42未训练基座评测之前。需要时充分使用DeepSeek API，额度不要限制过死。',
        'scope':'60 predeclared train fixtures plus the original fixed 17-task capacity suite and necessary offline source-bound reviews; stop before dev42.',
        'old_token_limit':old['batch_token_limit'],'new_token_limit':updated['batch_token_limit'],
        'old_call_limit':old['max_calls'],'new_call_limit':updated['max_calls'],
        'reason':'The previous batch already used over 6M units. 12 full repair variants, 48 short/boundary fixtures and 17 fixed capacity cases need a new finite collection envelope. Complete instant workflow measured 54 API calls and 558221 tokens; delayed cases add wait/verification/continuation.',
        'cash_budget_unchanged':True,'platform_quota_or_overage_changed':False,
        'same_batch_id':old['batch_id'],'old_usage_reset':False,'ordinary_paid_enabled':False,'time_unix':time.time(),
        'driver_sha256':sha(Path(__file__))}
    (OUT/'authorization.json').write_text(json.dumps(authorization,ensure_ascii=False,indent=2)+'\n')
    temp=CONTROL.with_name(CONTROL.name+'.collection-envelope.tmp')
    with temp.open('x') as stream:json.dump(updated,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    os.replace(temp,CONTROL)
    assert snapshot(updated)==before,'Prior ledger rows or receipts changed.'
    assert {k:v for k,v in updated.items() if k not in {'batch_token_limit','max_calls'}}=={k:v for k,v in old.items() if k not in {'batch_token_limit','max_calls'}}
    (OUT/'control.after.json').write_bytes(CONTROL.read_bytes())
    result={'status':'verified_project_envelope_increase','authorization_sha256':sha(OUT/'authorization.json'),
        'before_control_sha256':sha(OUT/'control.before.json'),'after_control_sha256':sha(CONTROL),
        'prior_receipts_preserved':len(before['receipts']),'prior_tables_preserved':list(before['tables']),
        'cash_budget_unchanged':True,'batch_identity_unchanged':True,'api_requests_sent':0,'ordinary_paid_enabled':False}
    (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
