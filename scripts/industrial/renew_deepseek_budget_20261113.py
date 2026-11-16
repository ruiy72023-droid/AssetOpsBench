"""Apply the user's broader DeepSeek usage authorization without resetting spend."""
import hashlib,json,sqlite3,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.cash_allowance_extension import increase,policy_sha


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(cfg):
    tables={}
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        for name in ['reservations','cash_reservations','cash_halts']:
            tables[name]=db.execute('select * from '+name+' order by 1').fetchall()
        assert not db.execute("select 1 from reservations where status in ('reserved','settling')").fetchone()
    receipts={str(p):sha(p) for p in sorted(Path(cfg['receipt_directory']).glob('*.json'))}
    return {'tables':tables,'receipt_sha256':receipts}


def main():
    out=ROOT/'artifacts/industrial/deepseek_budget_renewal_20261113'
    assert out.exists() and not (out/'authorization.json').exists(),'never automatically repeat a migration'
    control=Path('/opt/data/private/industrial-persistent/api_spending_control.json')
    before_raw=control.read_bytes();before=json.loads(before_raw);assert before['paid_api_enabled'] is False
    initial=snapshot(before);assert all(r[3] is not None for r in initial['tables']['cash_reservations'])
    expires=int(time.time())+30*86400
    authorization={'user_instruction':'不要舍不得用Deepseek的API，需要的时候尽管用，额度不要限制的太死。',
        'scope':'Necessary AssetOpsBench semantic reviews, difficult-case analysis and Judge validation. Size batches to the real work; do not ask again for routine necessary calls.',
        'old_limit_cny':before['cash_budget']['limit_micro_cny']/1000000,'new_initial_project_limit_cny':50,
        'new_expires_unix':expires,'budget_is_platform_balance':False,'platform_recharged':False,
        'future_budget_policy':'Adjust according to the concrete work; this initial project envelope is not an immutable user spending ceiling. Retain usage and unknown-cost reservations.',
        'old_control_sha256':sha(control),'source_sha256':{'migration_driver':sha(__file__),'extension':sha(ROOT/'src/industrial_agent/cash_allowance_extension.py')},
        'ordinary_api_activation':False,'old_protocol_replay':False,'time_unix':time.time()}
    (out/'control.before.json').write_bytes(before_raw)
    with sqlite3.connect('file:'+before['ledger_path']+'?mode=ro',uri=True) as source,sqlite3.connect(out/'ledger.before.sqlite') as dest:source.backup(dest)
    (out/'before_state.json').write_text(json.dumps(initial,indent=2)+'\n')
    (out/'authorization.json').write_text(json.dumps(authorization,ensure_ascii=False,indent=2)+'\n')
    reference='User 2026-11-13 authorizes needed DeepSeek API use with flexible project budgets; '+str(out/'authorization.json')+' sha256='+sha(out/'authorization.json')
    result=increase(control,new_limit_micro=50000000,expected_control_sha256=sha(control),authorization_reference=reference,new_expires_unix=expires)
    after=json.loads(control.read_text());final=snapshot(after)
    assert initial['tables']==final['tables'],'prior requests, cash usage and halts must remain byte-equivalent as row values'
    for p,h in initial['receipt_sha256'].items():assert sha(p)==h,p
    assert {k:v for k,v in before.items() if k!='cash_budget'}=={k:v for k,v in after.items() if k!='cash_budget'}
    old=before['cash_budget'];new=after['cash_budget']
    assert {k:v for k,v in old.items() if k not in {'limit_micro_cny','expires_unix','authorization_reference'}}=={k:v for k,v in new.items() if k not in {'limit_micro_cny','expires_unix','authorization_reference'}}
    assert new['id']==old['id'] and new['limit_micro_cny']==50000000 and new['expires_unix']==expires
    with sqlite3.connect('file:'+after['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('select limit_micro,policy_sha from cash_allowances where id=?',(new['id'],)).fetchone()==(50000000,policy_sha(new))
        assert db.execute('select status from cash_budget_migrations where migration_id=?',(result['migration_id'],)).fetchone()==('active',)
    (out/'control.after.json').write_bytes(control.read_bytes())
    (out/'after_state.json').write_text(json.dumps(final,indent=2)+'\n')
    proof={**result,'status':'verified_budget_increase_and_renewal','old_requests_preserved':True,
        'old_receipts_preserved':True,'old_halts_preserved':True,'only_cash_policy_changed':True,
        'api_requests_sent':0,'new_initial_project_limit_cny':50,'expires_unix':expires,
        'authorization_sha256':sha(out/'authorization.json'),'old_receipt_count':len(initial['receipt_sha256']),
        'platform_balance_verified':False,'files':{p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()}}
    (out/'result.json').write_text(json.dumps(proof,indent=2)+'\n')
    print(json.dumps({k:proof[k] for k in ['status','new_initial_project_limit_cny','retained_usage_upper_micro','remaining_after_retained_usage_micro','retained_cash_reservation_count','old_receipt_count','ordinary_paid_enabled','api_requests_sent','expires_unix']}))

if __name__=='__main__':main()
