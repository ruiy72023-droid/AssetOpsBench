"""Preserve an immutable local copy before persisting a paid API response.

Only JSON storage changes. No HTTP retries, task replay, response decoding,
message changes, overwrite, or repair of the previously lost response.
"""
import hashlib
import json
import os
from pathlib import Path
import time
import uuid


def sync_local(path, raw):
    with path.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def persist_exclusive(path, raw):
    """A final name becomes visible only after full write, fsync and read-back."""
    stage = path.with_name('.' + path.name + '.stage.' + uuid.uuid4().hex)
    try:
        sync_local(stage, raw)
        if stage.read_bytes() != raw:
            raise OSError('Persisted JSON read-back differs')
        os.link(stage, path)  # Atomic, refuses an existing destination.
        if path.read_bytes() != raw:
            raise OSError('Committed JSON read-back differs')
    finally:
        try:
            stage.unlink(missing_ok=True)
        except OSError:
            pass  # Never mask the original error or invalidate a verified copy.


class DurableWriter:
    def __init__(self, allowed_root, spool):
        self.allowed_root = Path(allowed_root).resolve()
        self.spool = Path(spool).resolve()
        if self.spool.is_relative_to('/opt/data/private'):
            raise ValueError('Primary response spool must use local storage')
        self.spool.mkdir(parents=True, exist_ok=True)

    def __call__(self, path, value):
        path = Path(path).absolute()
        if not path.resolve().is_relative_to(self.allowed_root):
            raise ValueError('JSON write outside the fixed collection scope')
        if path.exists() or path.is_symlink():
            raise FileExistsError('Never overwrite collection evidence: ' + str(path))
        # Identical serialized bytes to the established writer. Serialization
        # precedes final-name creation so an encoding failure leaves no empty file.
        raw = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf8')
        identity = hashlib.sha256(str(path).encode()).hexdigest()
        local = self.spool / (identity + '.json')
        sync_local(local, raw)
        metadata = {'destination': str(path), 'bytes': len(raw),
                    'sha256': hashlib.sha256(raw).hexdigest(), 'recorded_unix': time.time(),
                    'no_network_retry': True}
        sync_local(self.spool / (identity + '.metadata.json'),
                   (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode('utf8'))
        fd = os.open(self.spool, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            persist_exclusive(path, raw)
        except Exception as error:
            failure = {**metadata, 'kind': type(error).__name__, 'errno': getattr(error, 'errno', None),
                       'message': str(error)[:400], 'local_response_preserved': True}
            sync_local(self.spool / (identity + '.failure.json'),
                       (json.dumps(failure, ensure_ascii=False, indent=2) + '\n').encode('utf8'))
            raise
