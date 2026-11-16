import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/industrial/durable_collection_io_20261116.py'
spec = importlib.util.spec_from_file_location('durable_collection_test', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_remote_failure_retains_exact_local_response_and_errno(tmp_path, monkeypatch):
    out = tmp_path / 'scope'
    out.mkdir()
    writer = module.DurableWriter(out, tmp_path / 'local_spool')
    def fail(path, raw):
        raise OSError(5, 'injected I/O failure')
    monkeypatch.setattr(module, 'persist_exclusive', fail)
    response = {'data': {'usage': {'total_tokens': 4868}, 'message': 'actual response 中文'}}
    with pytest.raises(OSError):
        writer(out / 'response.json', response)
    assert not (out / 'response.json').exists()
    payload = [p for p in writer.spool.glob('*.json') if '.metadata.' not in p.name and '.failure.' not in p.name]
    assert len(payload) == 1 and json.loads(payload[0].read_bytes()) == response
    failure = json.loads(next(writer.spool.glob('*.failure.json')).read_text())
    assert failure['errno'] == 5 and failure['local_response_preserved']


def test_success_matches_original_json_bytes_and_never_overwrites(tmp_path):
    out = tmp_path / 'scope'
    out.mkdir()
    writer = module.DurableWriter(out, tmp_path / 'spool')
    target = out / 'response.json'
    value = {'中文': ['data', 1], 'usage': 3}
    writer(target, value)
    expected = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    assert target.read_bytes() == expected
    with pytest.raises(FileExistsError):
        writer(target, {'changed': True})
    assert target.read_bytes() == expected


def test_partial_remote_file_never_appears_under_final_name(tmp_path, monkeypatch):
    out = tmp_path / 'scope'
    out.mkdir()
    writer = module.DurableWriter(out, tmp_path / 'spool')
    original = module.sync_local
    def partial(path, raw):
        if '.stage.' in path.name:
            path.write_bytes(raw[:4])
            raise OSError(5, 'injected partial write')
        original(path, raw)
    monkeypatch.setattr(module, 'sync_local', partial)
    with pytest.raises(OSError):
        writer(out / 'response.json', {'actual_response': 'keep the complete original'})
    assert not (out / 'response.json').exists()
    assert not list(out.glob('*.stage.*'))


def test_unserializable_value_never_creates_empty_evidence(tmp_path):
    out = tmp_path / 'scope'
    out.mkdir()
    writer = module.DurableWriter(out, tmp_path / 'spool')
    with pytest.raises(TypeError):
        writer(out / 'response.json', {'bad': object()})
    assert not (out / 'response.json').exists()


def test_cannot_write_outside_scoped_operation(tmp_path):
    out = tmp_path / 'scope'
    out.mkdir()
    writer = module.DurableWriter(out, tmp_path / 'spool')
    with pytest.raises(ValueError):
        writer(tmp_path / 'outside.json', {'value': 1})
