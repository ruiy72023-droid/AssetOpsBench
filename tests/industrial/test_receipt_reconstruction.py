import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

PATH = Path(__file__).resolve().parents[2] / 'scripts/industrial/reconstruct_spending_from_receipts.py'
spec = importlib.util.spec_from_file_location('receipt_reconstruction', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def write(path, value):
    path.write_text(json.dumps(value))


def test_reconstruction_retains_original_unknown_and_blocks(tmp_path):
    journal = tmp_path / 'receipts'; journal.mkdir()
    write(journal / 'a_reserved.json', {'event': 'reserved', 'reservation_id': 'a', 'batch': 'b', 'reserved_tokens': 100})
    write(journal / 'a_settled.json', {'event': 'settled', 'reservation_id': 'a', 'batch': 'b', 'http_status': 429, 'reported_tokens': None})
    output = tmp_path / 'reconstructed.sqlite'
    result = module.reconstruct(journal, output, {'reservation_ids': ['a'], 'user_confirmed_zero': True, 'source': 'test user'})
    with sqlite3.connect(output) as db:
        assert db.execute('SELECT actual,status FROM reservations').fetchone() == (None, 'http_429')
        assert db.execute('SELECT reported_zero FROM user_confirmations').fetchone() == (0,)
        assert db.execute('SELECT reason FROM halted_batches').fetchone()[0] == 'isolated_reconstruction_not_authorized'
        assert db.execute('SELECT COUNT(*) FROM recovery_gaps').fetchone()[0] == 3
    assert result['active_ledger'] is False
    with pytest.raises(ValueError, match='overwrite'):
        module.reconstruct(journal, output, {})


def test_reconstruction_rejects_unpaired_or_unconfirmed_receipts(tmp_path):
    journal = tmp_path / 'receipts'; journal.mkdir()
    write(journal / 'a_reserved.json', {'event': 'reserved', 'reservation_id': 'a', 'batch': 'b', 'reserved_tokens': 100})
    output = tmp_path / 'reconstructed.sqlite'
    with pytest.raises(ValueError, match='incomplete'):
        module.reconstruct(journal, output, {'reservation_ids': [], 'user_confirmed_zero': True})
    assert not output.exists()
    write(journal / 'a_settled.json', {'event': 'settled', 'reservation_id': 'a', 'batch': 'b', 'http_status': 429, 'reported_tokens': None})
    with pytest.raises(ValueError, match='confirmation'):
        module.reconstruct(journal, output, {'reservation_ids': [], 'user_confirmed_zero': True})
    assert not output.exists()
