"""Real CouchDB + local SQLite protocol tests. No fake business database."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import uuid
from urllib.parse import quote

import httpx
import pytest

from industrial_agent.gateway.dispatcher import Gateway, approve, proposal
from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.state.store import Conflict, Store


@pytest.fixture
def system(tmp_path):
    run_id = "routea_" + uuid.uuid4().hex[:16]
    store = Store(tmp_path / "state.sqlite", ephemeral=True)
    adapter = CouchWorkorders(run_id)
    gateway = Gateway(store, adapter)
    yield store, adapter, gateway, run_id
    gateway.close()
    adapter.close()
    store.close()


def authorize(store, *, task_id="task", asset="SIM_CHILLER_01", action="create_workorder", args=None, target=None, rev=None):
    try:
        state = store.load_task(task_id)
    except KeyError:
        state = store.create_task(task_id, asset, [action])
    p = proposal(asset, action, args if args is not None else {"site_id": "MAIN", "description": "route A synthetic test"}, target_id=target, expected_rev=rev)
    return store.update_task(task_id, state["state_version"], event_id=uuid.uuid4().hex,
        proposal=p, approval=approve(p), permissions=[action])


def test_duplicate_creation_and_replay(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create")
    result = g.submit(op["operation_id"])
    assert result["status"] == "succeeded"
    raw = adapter.read(op["target_id"])
    assert len(raw["industrial_operations"]) == 1
    version = store.load_task("task")["state_version"]
    assert g.submit(op["operation_id"])["status"] == "succeeded"
    assert g.prepare("task", "create")["operation_id"] == op["operation_id"]
    assert adapter.read(op["target_id"])["_rev"] == raw["_rev"]
    assert store.load_task("task")["state_version"] == version
    assert store.replay("task") == store.load_task("task")


def test_read_success_after_goal_cancel_and_approval_revoke(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create")
    g.submit(op["operation_id"])
    state = store.load_task("task")
    a = copy.deepcopy(state["approval"]); a["revoked"] = True
    store.update_task("task", state["state_version"], event_id="cancel", lifecycle="CANCELLED", approval=a, goal_version=2)
    assert g.verify(op["operation_id"])["status"] == "succeeded"
    assert store.load_task("task")["lifecycle"] == "CANCELLED"


def test_response_loss_reconcile_has_one_effect(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create")
    real_apply = adapter.apply
    def lost(operation, current):
        real_apply(operation, current)
        raise httpx.ReadTimeout("synthetic transport response loss")
    adapter.apply = lost
    assert g.submit(op["operation_id"])["status"] == "unknown"
    assert g.barrier("SIM_CHILLER_01") == [op["operation_id"]]
    adapter.apply = real_apply
    result = g.recover()
    assert result[0]["status"] == "succeeded"
    assert len(adapter.read(op["target_id"])["industrial_operations"]) == 1
    assert not g.barrier("SIM_CHILLER_01")
    before = store.load_task("task")["state_version"]
    g.verify(op["operation_id"])
    assert store.load_task("task")["state_version"] == before


def test_missing_and_unavailable_preserve_unknown_and_allow_unrelated_asset(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create")
    real_apply = adapter.apply
    adapter.apply = lambda *args: (_ for _ in ()).throw(httpx.ReadTimeout("no definitive outcome"))
    assert g.submit(op["operation_id"])["status"] == "unknown"
    assert adapter.read(op["target_id"]) is None
    assert g.verify(op["operation_id"])["status"] == "unknown"
    authorize(store, task_id="dependent")
    with pytest.raises(Conflict):
        g.prepare("dependent", "new")
    authorize(store, task_id="independent", asset="SIM_CHILLER_02")
    assert g.prepare("independent", "new")["status"] == "pending"
    assert adapter.read(op["target_id"]) is None
    adapter.apply = real_apply


@pytest.mark.parametrize("change", ["revoked", "goal", "hash", "permission", "cancelled"])
def test_admission_rechecks_current_authority(system, change):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create")
    state = store.load_task("task")
    a = copy.deepcopy(state["approval"])
    fields = {"approval": a}
    if change == "revoked": a["revoked"] = True
    if change == "goal": fields["goal_version"] = 2
    if change == "hash": a["proposal_hash"] = "wrong"
    if change == "permission": fields["permissions"] = []
    if change == "cancelled": fields["lifecycle"] = "CANCELLED"
    store.update_task("task", state["state_version"], event_id="changed", **fields)
    with pytest.raises((PermissionError, Conflict)):
        g.submit(op["operation_id"])
    assert adapter.read(op["target_id"]) is None
    assert store.operation(op["operation_id"])["status"] == "pending"


def test_external_revision_invalidates_approved_write(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create"); g.submit(op["operation_id"])
    doc = adapter.read(op["target_id"])
    authorize(store, action="approve_workorder", args={}, target=op["target_id"], rev=doc["_rev"])
    next_op = g.prepare("task", "approve")
    doc["description"] = "external revision change"
    adapter.client.put(quote(doc["_id"], safe=""), json=doc).raise_for_status()
    assert g.submit(next_op["operation_id"])["status"] == "conflict"
    assert adapter.read(op["target_id"])["status"] == "WAPPR"


def test_duplicate_assignment_is_atomic_with_receipt(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create"); g.submit(op["operation_id"])
    doc = adapter.read(op["target_id"])
    authorize(store, action="approve_workorder", args={}, target=doc["_id"], rev=doc["_rev"])
    approved = g.prepare("task", "approve"); assert g.submit(approved["operation_id"])["status"] == "succeeded"
    doc = adapter.read(doc["_id"])
    authorize(store, action="assign_technician", args={"labor_code": "SIM_TECH", "hours": 2}, target=doc["_id"], rev=doc["_rev"])
    assign = g.prepare("task", "assign"); assert g.submit(assign["operation_id"])["status"] == "succeeded"
    g.submit(assign["operation_id"]); g.verify(assign["operation_id"])
    assert len(adapter.read(doc["_id"])["wplabor"]) == 1


def test_same_operation_different_payload_is_integrity_conflict(system):
    store, adapter, g, _ = system
    authorize(store)
    op = g.prepare("task", "create"); g.submit(op["operation_id"])
    doc = adapter.read(op["target_id"])
    doc["industrial_operations"][op["operation_id"]]["payload_hash"] = "tampered"
    adapter.client.put(quote(doc["_id"], safe=""), json=doc).raise_for_status()
    assert g.verify(op["operation_id"])["status"] == "conflict"
    assert len(adapter.read(doc["_id"])["industrial_operations"]) == 1
    assert g.barrier("SIM_CHILLER_01") == [op["operation_id"]]
    authorize(store, task_id="blocked_after_integrity_conflict")
    with pytest.raises(Conflict):
        g.prepare("blocked_after_integrity_conflict", "create")


def test_one_writer_ownership(system):
    store, adapter, g, _ = system
    with pytest.raises(BlockingIOError):
        Gateway(store, adapter)


def test_different_sqlite_file_cannot_own_same_business_namespace(system,tmp_path):
    _,adapter,_,_=system
    other=Store(tmp_path/"other.sqlite",ephemeral=True)
    try:
        with pytest.raises(BlockingIOError):Gateway(other,adapter)
    finally:other.close()


def test_current_query_failure_preserves_historical_success(system):
    store,adapter,g,_=system
    authorize(store)
    op=g.prepare("task","create");g.submit(op["operation_id"])
    receipt=store.operation(op["operation_id"])["receipt_json"]
    lookup=adapter.lookup
    adapter.lookup=lambda *args: (_ for _ in ()).throw(httpx.ReadTimeout("synthetic query unavailable"))
    result=g.verify(op["operation_id"])
    assert result["status"]=="succeeded" and result["receipt_json"]==receipt
    assert g.barrier("SIM_CHILLER_01")==[op["operation_id"]]
    adapter.lookup=lookup
    assert g.verify(op["operation_id"])["status"]=="succeeded"
    assert not g.barrier("SIM_CHILLER_01")


@pytest.mark.parametrize("point,expected,effects", [
    ("before_intent_commit", None, 0),
    ("after_intent_commit", "unknown", 0),
    ("before_business_send", "unknown", 0),
    ("after_business_commit", "succeeded", 1),
    ("after_ack_commit_before_projection", "succeeded", 1),
])
def test_actual_process_crash_windows(tmp_path, point, expected, effects):
    path = tmp_path / "crash.sqlite"
    run_id = "crash_" + uuid.uuid4().hex[:16]
    store = Store(path, ephemeral=True); authorize(store); store.close()
    worker = Path(__file__).with_name("crash_worker.py")
    r = subprocess.run([sys.executable, str(worker), str(path), run_id, point], timeout=60)
    assert r.returncode == 77
    store = Store(path, ephemeral=True); adapter = CouchWorkorders(run_id); g = Gateway(store, adapter)
    try:
        g.recover()
        rows = store.connection.execute("SELECT * FROM operations").fetchall()
        if expected is None:
            assert not rows
        else:
            assert len(rows) == 1 and rows[0]["status"] == expected
            doc = adapter.read(rows[0]["target_id"])
            assert (len(doc["industrial_operations"]) if doc else 0) == effects
        assert store.replay("task") == store.load_task("task")
        assert store.connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        g.close(); adapter.close(); store.close()


def test_stale_snapshot_update_rolls_back(system):
    store, _, _, _ = system
    s = store.create_task("cas", "SIM_CHILLER_01", [])
    store.update_task("cas", s["state_version"], event_id="one", lifecycle="WAITING_USER")
    with pytest.raises(Conflict):
        store.update_task("cas", s["state_version"], event_id="two", lifecycle="CANCELLED")
    assert store.load_task("cas")["lifecycle"] == "WAITING_USER"
    assert store.replay("cas") == store.load_task("cas")
