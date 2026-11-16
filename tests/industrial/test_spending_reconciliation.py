"""Financial confirmation tests never contact a paid endpoint."""
import json
from pathlib import Path
import sqlite3

import pytest

from industrial_agent import spending
from industrial_agent.spending_reconciliation import reconcile_unbilled_429
from tests.industrial.test_spending import setup


def failed(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,max_calls=20,max_inflight=1)
    r=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(r,None,429,failure_reason='RuntimeError')
    return cfg,r['id']


def snapshot(cfg):
    with sqlite3.connect(cfg['ledger_path']) as db:
        return (db.execute('SELECT * FROM reservations ORDER BY rowid').fetchall(),
                db.execute('SELECT * FROM halted_batches ORDER BY rowid').fetchall())


def test_platform_no_charge_confirmation_preserves_originals_and_unknown_tokens(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch);before=snapshot(cfg)
    old_receipts={p:p.read_bytes() for p in Path(cfg['receipt_directory']).glob('*.json')}
    result=reconcile_unbilled_429(cfg,rid,'Synthetic user report: platform explicitly confirms no charge')
    assert result['token_usage']=='unknown' and result['reserved_units_retained']>512
    assert snapshot(cfg)==before
    assert all(p.read_bytes()==raw for p,raw in old_receipts.items())
    receipt=json.loads(Path(result['receipt']).read_text())
    assert receipt['source_kind']=='user_reported_platform_confirmation'
    assert receipt['independent_platform_api_verification'] is False
    assert receipt['platform_record_id'] is None
    assert spending.reserve('deepseek-flash',[],{'max_tokens':512})['id']!=rid


def test_reconciliation_requires_explicit_confirmation_and_only_accepts_unknown_429(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch)
    with pytest.raises(spending.SpendingBlocked,match='confirmation'):reconcile_unbilled_429(cfg,rid,'')
    with sqlite3.connect(cfg['ledger_path']) as db:db.execute("UPDATE reservations SET status='http_403' WHERE id=?",(rid,))
    with pytest.raises(spending.SpendingBlocked,match='original settled'):reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')


@pytest.mark.parametrize('lost',['reconciliation','original','resolution'])
def test_missing_or_modified_evidence_blocks_again_without_clearing_history(tmp_path,monkeypatch,lost):
    cfg,rid=failed(tmp_path,monkeypatch);result=reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    if lost=='reconciliation':Path(result['receipt']).write_text('{}')
    elif lost=='original':(Path(cfg['receipt_directory'])/(rid+'_settled.json')).unlink()
    else:
        p=next(Path(cfg['receipt_directory']).glob('*_halt_resolved.json'));p.write_text('{}')
    with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[],{'max_tokens':512})


def test_new_known_usage_failure_invalidates_old_resolution_and_stops_next_request(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch);reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    second=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(second,{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},200,failure_reason='IncompleteResponseError')
    with pytest.raises(spending.SpendingBlocked,match='halted'):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT status FROM batch_halt_resolutions').fetchone()==('invalidated',)
        assert db.execute('SELECT actual FROM reservations WHERE id=?',(rid,)).fetchone()==(None,)


def test_successful_new_request_does_not_reactivate_old_halt(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch);reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    second=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(second,{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},200)
    assert spending.reserve('deepseek-flash',[],{'max_tokens':512})


def test_failed_durable_reconciliation_cannot_unlock_a_request(tmp_path,monkeypatch):
    from industrial_agent import spending_reconciliation as reconciliation
    cfg,rid=failed(tmp_path,monkeypatch)
    def fail(*args):raise OSError('synthetic NFS error')
    monkeypatch.setattr(reconciliation,'persist',fail)
    with pytest.raises(OSError):reconciliation.reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[],{'max_tokens':512})


def test_reconcile_is_idempotent_and_does_not_reset_counts(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch);reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    count=len(list(Path(cfg['receipt_directory']).glob('*.json')))
    assert reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')['status']=='already_reconciled'
    assert len(list(Path(cfg['receipt_directory']).glob('*.json')))==count
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==1


def test_reconciliation_does_not_open_paid_flag_or_model_validation_gates(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch)
    cfg['paid_api_enabled']=False;cfg['total_output_limit_validated_models']=[]
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    reconcile_unbilled_429(cfg,rid,'Synthetic confirmation')
    with pytest.raises(spending.SpendingBlocked,match='paused'):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    assert json.loads((tmp_path/'control.json').read_text())==cfg


def test_second_429_requires_its_own_confirmation_and_keeps_previous_resolution_receipt(tmp_path,monkeypatch):
    cfg,rid=failed(tmp_path,monkeypatch);reconcile_unbilled_429(cfg,rid,'Synthetic first confirmation')
    first_resolution=next(Path(cfg['receipt_directory']).glob('*_halt_resolved.json'))
    old=first_resolution.read_bytes()
    second=spending.reserve('deepseek-flash',[],{'max_tokens':512})
    spending.settle(second,None,429,failure_reason='RuntimeError')
    with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    assert reconcile_unbilled_429(cfg,rid,'Synthetic first confirmation')['status']=='already_reconciled'
    with pytest.raises(spending.SpendingBlocked):spending.reserve('deepseek-flash',[],{'max_tokens':512})
    reconcile_unbilled_429(cfg,second['id'],'Synthetic second explicit confirmation')
    assert first_resolution.read_bytes()==old
    assert len(list(Path(cfg['receipt_directory']).glob('*_halt_resolved.json')))==2
    assert spending.reserve('deepseek-flash',[],{'max_tokens':512})
