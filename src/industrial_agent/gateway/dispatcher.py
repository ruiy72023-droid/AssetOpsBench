"""Route-A intent/outbox, scoped barriers and crash reconciliation.

This first slice implements workorders; simulation controls are not yet exposed.
"""
from __future__ import annotations

import fcntl
import json
import math
from pathlib import Path
import tempfile
from datetime import datetime, timezone

from industrial_agent.audit import stamp
from industrial_agent.state.store import Conflict, canonical, digest


SIM_ACTIONS = {"sim_start", "sim_stop", "sim_inspect", "sim_maintenance", "sim_set_parameter"}
ACTIONS = {"create_workorder", "approve_workorder", "start_workorder", "assign_technician", "close_workorder", "cancel_workorder"} | SIM_ACTIONS


class DefinitiveNoEffect(Exception):
    """Trusted local pre-send failure: no remote request was issued."""


def proposal(asset_id, action, arguments, *, target_id=None, expected_rev=None, version=1):
    if action not in ACTIONS:
        raise ValueError("unsupported action")
    if action == "create_workorder":
        if set(arguments) != {"site_id", "description"} or not isinstance(arguments["description"], str) or not 1 <= len(arguments["description"]) <= 100:
            raise ValueError("invalid create payload")
        if not isinstance(arguments["site_id"], str) or not arguments["site_id"].isalnum() or arguments["site_id"] != arguments["site_id"].upper():
            raise ValueError("invalid site")
    elif not target_id or not expected_rev:
        raise ValueError("update requires target and current business revision")
    if action == "assign_technician":
        if set(arguments) != {"labor_code", "hours"} or not isinstance(arguments["labor_code"], str) or not arguments["labor_code"] or isinstance(arguments["hours"], bool) or not isinstance(arguments["hours"], (int, float)) or not math.isfinite(arguments["hours"]) or arguments["hours"] <= 0:
            raise ValueError("invalid assignment")
    if action in {"approve_workorder", "cancel_workorder",'start_workorder'} and arguments:
        raise ValueError("unexpected action arguments")
    if action == "close_workorder":
        if set(arguments)!={'certificate_id'} or not isinstance(arguments['certificate_id'],str) or not arguments['certificate_id'].startswith('completion_'):
            raise ValueError('close requires an independently issued certificate ID')
    if action in {"sim_start", "sim_stop"} and arguments:
        raise ValueError("unexpected simulation arguments")
    if action == "sim_inspect" and arguments != {"inspection": "condenser"}:
        raise ValueError("unsupported simulation inspection")
    if action == "sim_maintenance" and arguments != {"procedure": "clean_condenser"}:
        raise ValueError("unsupported simulation maintenance")
    if action == "sim_set_parameter":
        if set(arguments) != {"point", "value"} or arguments["point"] != "temperature_setpoint" or isinstance(arguments["value"], bool) or not isinstance(arguments["value"], (int,float)) or not 5 <= arguments["value"] <= 15:
            raise ValueError("out of synthetic parameter bounds")
    payload = {"asset_id": asset_id, "action": action, "arguments": arguments}
    p = {"id": "proposal_" + digest([payload, target_id, expected_rev, version])[:24], "version": version,
         "payload": payload, "target_id": target_id, "expected_rev": expected_rev}
    p["hash"] = digest(p)
    return p


def approve(p, *, goal_version=1, principal="synthetic_operator", expires_at=None):
    return {"id": "approval_" + p["hash"][:24], "proposal_hash": p["hash"], "proposal_id": p["id"],
            "proposal_version": p["version"], "goal_version": goal_version, "principal": principal,
            "allowed_effects": [p["payload"]["action"]], "expires_at": expires_at, "revoked": False, "synthetic": True}


class Gateway:
    def __init__(self, store, adapter, *, fault=None,reconcile_on_open=True):
        self.store, self.adapter, self.fault = store, adapter, fault
        # Ownership is scoped to the business run, not the SQLite filename.
        # Two local files must not create two writers for one CouchDB namespace.
        domain=adapter.db_name.rsplit("_",1)[0]
        locks=Path(tempfile.gettempdir())/"industrial_gateway_locks"
        locks.mkdir(exist_ok=True)
        self.owner = (locks/(domain+".lock")).open("a")
        try:
            fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.owner.close()
            raise
        self.projection = {}
        try:
            self.recovery_report=self.recover() if reconcile_on_open else []
        except BaseException:
            self.close()
            raise

    def hit(self, point):
        if self.fault:
            self.fault(point)

    def validate(self, state, p):
        expected = {k: v for k,v in p.items() if k != "hash"}
        if digest(expected) != p["hash"]:
            raise Conflict("proposal hash invalid")
        # Revalidate all payload fields and action support on every admission.
        rebuilt = proposal(p["payload"]["asset_id"], p["payload"]["action"], p["payload"]["arguments"],
                           target_id=p["target_id"], expected_rev=p["expected_rev"], version=p["version"])
        if rebuilt != p:
            raise Conflict("proposal identity invalid")
        if p["payload"]["action"] not in self.adapter.supported_actions:
            raise ValueError("action not supported by this business adapter")
        from industrial_agent.state.planning import validate_provenance
        validate_provenance(state,p['hash'])
        if state.get('approval',{}):
            parent=state['approval'].get('parent_plan_hash')
            if parent and not (state.get('plan_progress') or {}).get('operations'):validate_provenance(state,parent)
        a = state.get("approval")
        if state["lifecycle"] != "RUNNING" or state["asset_id"] != p["payload"]["asset_id"]:
            raise Conflict("task is inactive or wrong asset")
        if p["payload"]["action"] not in state["permissions"]:
            raise PermissionError("task permission does not cover effect")
        if not a or a["revoked"] or a["proposal_id"] != p["id"] or a["proposal_version"] != p["version"] or a["proposal_hash"] != p["hash"] or a["goal_version"] != state["goal_version"] or p["payload"]["action"] not in a["allowed_effects"]:
            raise PermissionError("approval is absent, revoked or stale")
        if a.get("expires_at") and datetime.fromisoformat(a["expires_at"]) <= datetime.now(timezone.utc):
            raise PermissionError("approval expired")
        if a.get("parent_plan_hash"):
            plan=state.get("approved_plan") or {}
            grant=state.get("plan_approval") or {}
            progress=state.get("plan_progress") or {}
            if not plan or digest({k:v for k,v in plan.items() if k!="hash"})!=plan.get("hash"):
                raise PermissionError("parent plan integrity failure")
            if grant.get("revoked") or grant.get("plan_hash")!=plan["hash"] or a["parent_plan_hash"]!=plan["hash"] or grant.get("goal_version")!=state["goal_version"]:
                raise PermissionError("parent plan approval invalid")
            if grant.get("expires_at") and datetime.fromisoformat(grant["expires_at"])<=datetime.now(timezone.utc):
                raise PermissionError("parent plan approval expired")
            index=progress.get("index",-1)
            if not 0<=index<len(plan["steps"]):raise PermissionError("plan step outside approved scope")
            step=plan["steps"][index]
            if p["payload"]["action"]!=step["action"] or p["payload"]["arguments"]!=step["arguments"] or p["target_id"]!=plan["asset_id"] or p["expected_rev"]!=progress["expected_rev"]:
                raise PermissionError("step changed outside approved plan")

    def barrier(self, asset_id, exclude=None):
        rows = self.store.connection.execute("SELECT operation_id,payload_json,status,verification_json FROM operations WHERE status IN ('pending','submitted','unknown','conflict','succeeded')").fetchall()
        return [r["operation_id"] for r in rows if r["operation_id"] != exclude
                and json.loads(r["payload_json"])["asset_id"] == asset_id
                and (r["status"] in {"pending","submitted","unknown"}
                     or r["status"] == "conflict" and json.loads(r["verification_json"] or "{}").get("error_kind") == "identity_conflict"
                     or r["status"] == "succeeded" and json.loads(r["verification_json"] or "{}").get("error_kind"))]

    def prepare(self, task_id, step_key):
        with self.store.transaction() as db:
            state = self.store.load_task(task_id)
            p = state["proposal"]
            if not p:
                raise PermissionError("proposal absent")
            operation_id = "op_" + digest([task_id, p["id"], p["version"], step_key])[:40]
            existing = self.store.operation(operation_id)
            if existing:
                if existing["payload_hash"] != digest(p["payload"]):
                    raise Conflict("operation id reused for different payload")
                return existing
            self.validate(state, p)
            if self.barrier(state["asset_id"]):
                raise Conflict("unresolved operation blocks dependent write")
            target = p["target_id"]
            if p["payload"]["action"] == "create_workorder":
                target = "wo:" + p["payload"]["arguments"]["site_id"] + ":" + operation_id
            now = stamp()
            db.execute("INSERT INTO operations(operation_id,task_id,proposal_id,proposal_version,logical_step_key,approval_id,payload_hash,payload_json,target_type,target_id,expected_rev,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (operation_id, task_id, p["id"], p["version"], step_key, state["approval"]["id"], digest(p["payload"]), canonical(p["payload"]), self.adapter.target_type, target, p["expected_rev"], "pending", now, now))
            db.execute("INSERT INTO outbox(operation_id,delivery_state,attempt_count,updated_at) VALUES (?, 'pending', 0, ?)", (operation_id, now))
            db.execute("INSERT INTO business_views VALUES (?,?,NULL,NULL,'reconciling','{}') ON CONFLICT(source_db,object_id) DO UPDATE SET sync_status='reconciling'", (self.adapter.db_name, target))
            state["operations"][operation_id] = "pending"
            self.store.commit_snapshot(db, state, state["state_version"], operation_id + ":prepared", "operation_prepared")
            self.hit("before_intent_commit")
        self.hit("after_intent_commit")
        return self.store.operation(operation_id)

    def acknowledge(self, op, status, *, receipt=None, document=None, error_kind=None, origin="model_verify"):
        if receipt is None and op.get("receipt_json"):
            receipt=json.loads(op["receipt_json"])
        with self.store.transaction() as db:
            now = stamp()
            db.execute("UPDATE operations SET status=?,receipt_json=?,verification_json=?,updated_at=? WHERE operation_id=?",
                       (status, canonical(receipt) if receipt else None, canonical({"origin": origin, "error_kind": error_kind,'terminal_no_effect':error_kind=='DefinitiveNoEffect' or (status=='failed' and json.loads(op.get('verification_json') or '{}').get('terminal_no_effect',False))}), now, op["operation_id"]))
            db.execute("UPDATE outbox SET delivery_state=?,last_error_kind=?,updated_at=? WHERE operation_id=?",
                       ("closed" if status in ("succeeded", "failed", "conflict") else "reconcile_required", error_kind, now, op["operation_id"]))
            db.execute("UPDATE business_views SET observed_rev=?,verified_at=?,sync_status=?,snapshot_json=? WHERE source_db=? AND object_id=?",
                       ((document or {}).get("_rev"), now if document else None,
                        "fresh" if document and status in ("succeeded", "conflict") else "unavailable" if error_kind else "reconciling",
                        canonical(document or {}), self.adapter.db_name, op["target_id"]))
            state = self.store.load_task(op["task_id"])
            state["operations"][op["operation_id"]] = status
            attempt=db.execute('SELECT attempt_count FROM outbox WHERE operation_id=?',(op['operation_id'],)).fetchone()[0]
            self.store.commit_snapshot(db, state, state["state_version"], op["operation_id"] + ":" + status+':'+str(attempt), origin)
            self.hit("before_ack_commit")
        self.hit("after_ack_commit_before_projection")
        self.projection[op["task_id"]] = self.store.load_task(op["task_id"])
        return self.store.operation(op["operation_id"])

    def verify(self, operation_id, *, origin="model_verify"):
        op = self.store.operation(operation_id)
        if not op:
            raise KeyError(operation_id)
        try:
            receipt, document = self.adapter.lookup(op)
            if receipt and receipt.get("execution_status") == "applied":
                if receipt.get("asset_id") != json.loads(op["payload_json"])["asset_id"] or receipt.get("target_id") != op["target_id"]:
                    raise Conflict("receipt asset/target mismatch")
                return self.acknowledge(op, "succeeded", receipt=receipt, document=document, origin=origin)
            if receipt and receipt.get("execution_status") == "accepted":
                return self.acknowledge(op, "submitted", receipt=receipt, document=document, origin=origin)
            if receipt and receipt.get("execution_status") == "rejected":
                return self.acknowledge(op, "failed", receipt=receipt, document=document, origin=origin)
            if op["status"] == "succeeded":
                # Historical local success stays historical; a missing remote
                # receipt is an integrity problem, never permission to repeat.
                raise Conflict("previously verified business receipt is missing")
            if op['status']=='failed' and json.loads(op.get('verification_json') or '{}').get('terminal_no_effect'):
                return self.acknowledge(op,'failed',document=document,error_kind='DefinitiveNoEffect',origin=origin)
            return self.acknowledge(op, "unknown", document=document, origin=origin)
        except Conflict:
            return self.acknowledge(op, "conflict", error_kind="identity_conflict", origin=origin)
        except Exception as e:
            if op["status"] == "succeeded":
                # Current service availability does not erase historical proof.
                # The unavailable observation still blocks dependent new writes.
                return self.acknowledge(op,"succeeded",error_kind=type(e).__name__,origin=origin)
            if op['status']=='failed' and json.loads(op.get('verification_json') or '{}').get('terminal_no_effect'):
                return self.acknowledge(op,'failed',error_kind=type(e).__name__,origin=origin)
            return self.acknowledge(op, "unknown", error_kind=type(e).__name__, origin=origin)

    def submit(self, operation_id,*,_verified_retry=False):
        op = self.store.operation(operation_id)
        if not op:
            raise KeyError(operation_id)
        if op["status"] == "succeeded":
            # Read-only historical result survives approval/goal changes.
            return op
        attempts = self.store.connection.execute("SELECT attempt_count FROM outbox WHERE operation_id=?", (operation_id,)).fetchone()[0]
        if op["status"] != "pending" or (attempts and not _verified_retry):
            return self.verify(operation_id)
        try:
            existing, current = self.adapter.lookup(op)
        except Exception as e:
            return self.acknowledge(op, "unknown", error_kind=type(e).__name__)
        if existing:
            return self.verify(operation_id)
        if self.barrier(json.loads(op["payload_json"])["asset_id"], exclude=operation_id):
            raise Conflict("unresolved asset write barrier")
        # Re-read current business state on every write, regardless of cache TTL.
        if op["expected_rev"] != (current or {}).get("_rev"):
            return self.acknowledge(op, "conflict", document=current, error_kind="stale_business_revision")
        with self.store.transaction() as db:
            state = self.store.load_task(op["task_id"])
            self.validate(state, state["proposal"])
            if state["proposal"]["id"] != op["proposal_id"] or state["approval"]["id"] != op["approval_id"]:
                raise PermissionError("proposal changed before send")
            db.execute("UPDATE operations SET status='submitted',updated_at=? WHERE operation_id=?", (stamp(), operation_id))
            db.execute("UPDATE outbox SET delivery_state='dispatching',attempt_count=attempt_count+1,updated_at=? WHERE operation_id=?", (stamp(), operation_id))
            state["operations"][operation_id] = "submitted"
            self.store.commit_snapshot(db, state, state["state_version"], operation_id + ":submitted:"+str(attempts+1), "write_admitted")
        self.hit("before_business_send")
        try:
            self.adapter.apply(op, current)
        except DefinitiveNoEffect:
            return self.acknowledge(op,'failed',error_kind='DefinitiveNoEffect')
        except Conflict:
            # A CAS conflict can be a competing delivery of the same operation.
            return self.verify(operation_id)
        except Exception as e:
            return self.acknowledge(op, "unknown", error_kind=type(e).__name__)
        self.hit("after_business_commit")
        return self.verify(operation_id)

    def retry(self,operation_id):
        from industrial_agent.config import load_budget
        op=self.store.operation(operation_id)
        if not op or op['status']!='failed' or not json.loads(op['verification_json'] or '{}').get('terminal_no_effect'):
            raise PermissionError('retry requires trusted definitive terminal-no-effect evidence; unknown/404 is insufficient')
        attempts=self.store.connection.execute('SELECT attempt_count FROM outbox WHERE operation_id=?',(operation_id,)).fetchone()[0]
        if attempts>=load_budget()[0]['recovery']['max_verified_retry_attempts']:raise PermissionError('verified retry budget exhausted')
        receipt,current=self.adapter.lookup(op)
        if receipt:return self.verify(operation_id)
        if (current or {}).get('_rev')!=op['expected_rev']:raise Conflict('retry precondition changed')
        state=self.store.load_task(op['task_id']);self.validate(state,state['proposal'])
        if state['proposal']['id']!=op['proposal_id']:raise PermissionError('retry proposal changed')
        with self.store.transaction() as db:
            db.execute("UPDATE operations SET status='pending' WHERE operation_id=?",(operation_id,))
            db.execute("UPDATE outbox SET delivery_state='pending' WHERE operation_id=?",(operation_id,))
            state['operations'][operation_id]='pending'
            self.store.commit_snapshot(db,state,state['state_version'],operation_id+':retry:'+str(attempts),'policy_retry_granted')
        return self.submit(operation_id,_verified_retry=True)

    def recover(self):
        # Exclusive local writer ownership is held for the entire recovery.
        # It does not fence an in-flight remote request from a dead process;
        # absence of a receipt therefore remains unknown.
        rows = self.store.connection.execute("SELECT operation_id FROM operations WHERE status IN ('pending','submitted','unknown') AND target_type=?",(self.adapter.target_type,)).fetchall()
        return [self.verify(r[0], origin="automatic_reconcile") for r in rows]

    def close(self):
        fcntl.flock(self.owner, fcntl.LOCK_UN)
        self.owner.close()
