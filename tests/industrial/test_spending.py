import json
from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from industrial_agent.spending import reserve,settle,SpendingBlocked


def setup(tmp_path,monkeypatch,**options):
    cfg={'paid_api_enabled':True,'batch_id':'test','batch_token_limit':100000,'max_calls':3,'max_inflight':3,
         'max_input_bytes':64000,'max_output_tokens':2048,'allowed_models':['deepseek-flash'],
         'total_output_limit_validated_models':['deepseek-flash'],'ledger_path':str(tmp_path/'ledger.sqlite'),'receipt_directory':str(tmp_path/'receipts'),**options}
    path=tmp_path/'control.json';path.write_text(json.dumps(cfg));monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL',str(path));return cfg


def request():return reserve('deepseek-flash',[{'role':'user','content':'public'}],{'max_tokens':512})


def test_paused_or_oversize_requests_do_not_reserve_or_send(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,paid_api_enabled=False)
    with pytest.raises(SpendingBlocked,match='paused'):request()
    assert not (tmp_path/'ledger.sqlite').exists()
    setup(tmp_path,monkeypatch)
    with pytest.raises(SpendingBlocked,match='output'):reserve('deepseek-flash',[],{'max_tokens':32768})
    with pytest.raises(SpendingBlocked,match='input'):reserve('deepseek-flash',[{'role':'user','content':'x'*65000}],{'max_tokens':512})


def test_actual_usage_replaces_reservation_but_unknown_usage_keeps_it(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch);first=request();settle(first,{'total_tokens':25},200)
    second=request();settle(second,None,None)
    with sqlite3.connect(cfg['ledger_path']) as db:
        rows=db.execute('SELECT reserved,actual FROM reservations ORDER BY rowid').fetchall()
    assert rows[0][1]==25 and rows[1][1] is None and rows[1][0]>512
    assert len(list((tmp_path/'receipts').glob('*.json')))==4


def test_access_error_halts_subsequent_calls_and_restart_does_not_reset_spend(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch);first=request();settle(first,None,403)
    with pytest.raises(SpendingBlocked,match='halted'):request()
    # Simulate loss of local storage while durable charge receipts remain.
    (tmp_path/'ledger.sqlite').unlink()
    with pytest.raises(SpendingBlocked,match='ledger lost'):request()


def test_concurrent_process_equivalent_reservations_cannot_oversubscribe(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,max_calls=2)
    def attempt(_):
        try:return request()
        except SpendingBlocked:return None
    with ThreadPoolExecutor(max_workers=5) as pool:results=list(pool.map(attempt,range(5)))
    assert sum(r is not None for r in results)==2
    with sqlite3.connect(cfg['ledger_path']) as db:assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==2


def test_reported_output_over_request_halts_even_with_unused_input_reservation(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    first=request()
    assert first['reserved_tokens']>513
    settle(first,{'total_tokens':600,'completion_tokens':513},200)
    with pytest.raises(SpendingBlocked,match='halted'):request()


def test_enabling_paid_api_does_not_bypass_unvalidated_provider_total_output_contract(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,paid_api_enabled=True,total_output_limit_validated_models=[])
    with pytest.raises(SpendingBlocked,match='not been validated'):request()
    assert not (tmp_path/'ledger.sqlite').exists()
