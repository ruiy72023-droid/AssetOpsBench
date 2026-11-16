import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest


spec = importlib.util.spec_from_file_location('restore_checkpoint', Path(__file__).resolve().parents[2] / 'scripts/industrial/restore_spending_checkpoint_20261116.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture(tmp_path):
    checkpoint = tmp_path / 'before.sqlite'
    with sqlite3.connect(checkpoint) as db:
        db.executescript('''
        create table reservations(id text primary key,batch text,reserved integer,actual integer,status text);
        create table receipt_hashes(filename text primary key,sha256 text);
        create table recovery_gaps(name text primary key,detail text);
        insert into recovery_gaps values ('request_identities','historical identities incomplete');
        create table halted_batches(batch text primary key,reason text);
        insert into halted_batches values ('old','original halt');
        create table cash_reservations(reservation_id text primary key,allowance text,reserved_micro integer,usage_upper_micro integer);
        ''')
    journal = tmp_path / 'receipts'
    journal.mkdir()
    records = [
        {'reservation_id':'r1','event':'reserved','batch':'old','reserved_tokens':100,'cash_reservation':None},
        {'reservation_id':'r1','event':'settled','batch':'old','reported_tokens':None,'http_status':429,'halt_reason':'unknown_usage'},
        {'reservation_id':'r2','event':'reserved','batch':'old','reserved_tokens':120,'cash_reservation':{'id':'allowance','reserved_micro_cny':20}},
        {'reservation_id':'r2','event':'settled','batch':'old','reported_tokens':80,'http_status':200,'cash_usage':{'usage_based_peak_upper_micro_cny':10}},
    ]
    for row in records:
        (journal / (row['reservation_id'] + '_' + row['event'] + '.json')).write_text(json.dumps(row))
    return checkpoint, journal, tmp_path / 'live.sqlite', tmp_path / 'report.json'


def test_recovery_preserves_unknown_halts_and_cash(tmp_path):
    args = fixture(tmp_path)
    report = module.restore(*args)
    assert report['reservation_pairs'] == 2
    assert report['unknown_historical_usage_retained'] == 1
    assert report['old_identities_complete'] is False
    with sqlite3.connect(args[2]) as db:
        assert db.execute('select reason from halted_batches').fetchone() == ('original halt',)
        assert db.execute('select * from cash_reservations').fetchone() == ('r2','allowance',20,10)
        assert db.execute('select count(*) from recovery_gaps').fetchone() == (1,)


def test_missing_settlement_never_activates_ledger(tmp_path):
    args = fixture(tmp_path)
    (args[1] / 'r2_settled.json').unlink()
    with pytest.raises(AssertionError, match='Unsettled'):
        module.restore(*args)
    assert not args[2].exists()


def test_checkpoint_conflict_never_activates_ledger(tmp_path):
    args = fixture(tmp_path)
    with sqlite3.connect(args[0]) as db:
        db.execute("insert into reservations values ('r2','old',120,99,'http_200')")
    with pytest.raises(AssertionError, match='contradicts'):
        module.restore(*args)
    assert not args[2].exists()


def test_existing_ledger_never_overwritten(tmp_path):
    args = fixture(tmp_path)
    args[2].write_bytes(b'preserve-live')
    with pytest.raises(AssertionError, match='overwrite'):
        module.restore(*args)
    assert args[2].read_bytes() == b'preserve-live'
