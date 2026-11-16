from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from industrial_agent.audit import stamp


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path, *, ephemeral=False):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fs = subprocess.check_output(["findmnt", "-n", "-T", str(self.path.parent), "-o", "FSTYPE"], text=True).strip()
        if fs.startswith(("nfs", "cifs", "smb", "fuse")):
            raise ValueError("SQLite on this network filesystem is not validated; use local storage")
        if fs in ("overlay", "tmpfs") and not ephemeral:
            raise ValueError("container-local SQLite requires explicit ephemeral=True; production durability is not verified")
        self.connection = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA journal_mode=DELETE")
        self.connection.execute("PRAGMA synchronous=FULL")
        version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            sql = Path(__file__).with_name("schema.sql").read_text()
            self.connection.executescript("BEGIN IMMEDIATE;\n" + sql + "\nPRAGMA user_version=1;\nCOMMIT;")
        elif version != 1:
            raise ValueError("unsupported state schema version")

    @contextmanager
    def transaction(self):
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield self.connection
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def create_task(self, task_id, asset_id, permissions):
        snapshot = {"task_id": task_id, "asset_id": asset_id, "goal_version": 1,
                    "permissions": sorted(set(permissions)), "lifecycle": "RUNNING", "proposal": None,
                    "approval": None, "operations": {}, "synthetic": True}
        from industrial_agent.schemas import TaskState
        snapshot=TaskState.model_validate(snapshot).model_dump(exclude={'state_version'})
        with self.transaction() as db:
            db.execute("INSERT INTO task_snapshots VALUES (?,?,?,?,?)", (task_id, 0, "RUNNING", canonical(snapshot), stamp()))
            db.execute("INSERT INTO task_events(event_id,task_id,state_version,event_kind,payload_json,created_at) VALUES (?,?,?,?,?,?)",
                       (task_id + ":created", task_id, 0, "task_created", canonical({"snapshot": snapshot}), stamp()))
        return self.load_task(task_id)

    def load_task(self, task_id):
        row = self.connection.execute("SELECT * FROM task_snapshots WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return {**json.loads(row["snapshot_json"]), "state_version": row["state_version"]}

    def commit_snapshot(self, db, snapshot, expected_version, event_id, event_kind):
        if db.execute("SELECT 1 FROM task_events WHERE event_id=?", (event_id,)).fetchone():
            return False
        snapshot = dict(snapshot)
        snapshot.pop("state_version", None)
        from industrial_agent.schemas import TaskState
        snapshot=TaskState.model_validate(snapshot).model_dump(exclude={'state_version'})
        version = expected_version + 1
        r = db.execute("UPDATE task_snapshots SET state_version=?,lifecycle=?,snapshot_json=?,updated_at=? WHERE task_id=? AND state_version=?",
                       (version, snapshot["lifecycle"], canonical(snapshot), stamp(), snapshot["task_id"], expected_version))
        if r.rowcount != 1:
            raise Conflict("stale task state")
        db.execute("INSERT INTO task_events(event_id,task_id,state_version,event_kind,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                   (event_id, snapshot["task_id"], version, event_kind, canonical({"snapshot": snapshot}), stamp()))
        return True

    def update_task(self, task_id, expected_version, *, event_id,event_kind='task_updated', **fields):
        from industrial_agent.schemas import TaskState
        allowed = set(TaskState.model_fields)-{'task_id','asset_id','state_version','operations'}
        if fields.keys() - allowed:
            raise ValueError("unsupported task mutation")
        with self.transaction() as db:
            state = self.load_task(task_id)
            if 'goal_version' in fields and fields['goal_version']<state['goal_version']:
                raise Conflict('goal version cannot decrease')
            state.update(fields)
            self.commit_snapshot(db, state, expected_version, event_id, event_kind)
        return self.load_task(task_id)

    def operation(self, operation_id):
        row = self.connection.execute("SELECT * FROM operations WHERE operation_id=?", (operation_id,)).fetchone()
        return dict(row) if row else None

    def replay(self, task_id):
        events = self.connection.execute("SELECT state_version,payload_json FROM task_events WHERE task_id=? ORDER BY seq", (task_id,)).fetchall()
        if not events:
            raise KeyError(task_id)
        versions = [r["state_version"] for r in events]
        if versions != list(range(len(versions))):
            raise Conflict("event sequence is incomplete")
        return {**json.loads(events[-1]["payload_json"])["snapshot"], "state_version": versions[-1]}

    def backup(self, destination):
        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(destination)
        # Produce a consistent local backup before exporting immutable bytes to
        # the persistent share. Never run a live SQLite connection on NFS.
        with tempfile.TemporaryDirectory(prefix="industrial-backup-") as folder:
            local=Path(folder)/"backup.sqlite"
            with sqlite3.connect(local) as out:
                self.connection.backup(out)
            h=hashlib.sha256()
            with local.open("rb") as src,destination.open("xb") as target:
                while block:=src.read(1024*1024):
                    h.update(block);target.write(block)
                target.flush();os.fsync(target.fileno())
        return h.hexdigest()

    def close(self):
        self.connection.close()
