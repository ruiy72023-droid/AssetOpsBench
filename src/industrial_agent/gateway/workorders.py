from __future__ import annotations

import copy
from urllib.parse import quote
import httpx

from industrial_agent.native import namespace, service_config
from industrial_agent.state.store import Conflict


class CouchWorkorders:
    """Explicit project adapter: operation receipt and business effect share a document."""
    target_type = "workorder"
    supported_actions = {"create_workorder", "approve_workorder", "start_workorder", "assign_technician", "cancel_workorder", "close_workorder"}
    def __init__(self, run_id, *, config=None,completion_verifier=None):
        self.completion_verifier=completion_verifier
        c = config or service_config()
        self.db_name = namespace(run_id) + "workorder"
        self.client = httpx.Client(base_url=c["url"].rstrip("/") + "/" + self.db_name + "/",
            auth=(c["username"], c["password"]), timeout=300, trust_env=False,
            transport=httpx.HTTPTransport(retries=0))
        r = self.client.put("")
        if r.status_code not in (201, 202, 412):
            r.raise_for_status()

    def read(self, target_id):
        r = self.client.get(quote(target_id, safe=""))
        if r.status_code == 404:
            # Database absence and document absence are distinct.
            if r.json().get("reason") == "Database does not exist.":
                raise RuntimeError("business database unavailable")
            return None
        r.raise_for_status()
        return r.json()

    def lookup(self, op):
        doc = self.read(op["target_id"])
        record = (doc or {}).get("industrial_operations", {}).get(op["operation_id"])
        if record and record["payload_hash"] != op["payload_hash"]:
            raise Conflict("business operation identity payload conflict")
        return record, doc

    def apply(self, op, current):
        payload = __import__("json").loads(op["payload_json"])
        action, args = payload["action"], payload["arguments"]
        if action == "create_workorder":
            if current is not None:
                raise Conflict("create target exists without this operation receipt")
            doc = {"_id": op["target_id"], "type": "workorder", "wonum": op["target_id"].split(":")[-1],
                   "siteid": args["site_id"], "assetnum": payload["asset_id"], "status": "WAPPR",
                   "description": args["description"], "synthetic": True, "industrial_operations": {}}
        else:
            if not current or current.get("_rev") != op["expected_rev"]:
                raise Conflict("business revision changed")
            doc = copy.deepcopy(current)
            if doc.get("assetnum") != payload["asset_id"]:
                raise Conflict("wrong business asset")
            status = doc["status"]
            if action == "assign_technician":
                if status not in ("APPR", "INPRG"):
                    raise Conflict("assignment requires APPR or INPRG")
                doc.setdefault("wplabor", []).append({"laborcode": args["labor_code"], "laborhrs": args["hours"], "operation_id": op["operation_id"]})
            elif action == "approve_workorder":
                if status != "WAPPR":
                    raise Conflict("approval requires WAPPR")
                doc["status"] = "APPR"
            elif action == "close_workorder":
                if status != "INPRG" or self.completion_verifier is None:
                    raise Conflict("close requires INPRG and verification evidence")
                cert=self.completion_verifier.validate(args['certificate_id'],payload['asset_id'])
                doc['completion_evidence']=cert
                doc["status"] = "COMP"
            elif action == 'start_workorder':
                if status!='APPR':raise Conflict('workorder must be APPR before INPRG')
                doc['status']='INPRG'
            elif action == "cancel_workorder":
                if status not in ("WAPPR", "APPR", "INPRG"):
                    raise Conflict("terminal workorder cannot be cancelled")
                doc["status"] = "CAN"
            else:
                raise ValueError("unsupported write action")
        record = {"operation_id": op["operation_id"], "payload_hash": op["payload_hash"],
                  "target_id": op["target_id"], "asset_id": payload["asset_id"], "execution_status": "applied",
                  "action": action, "before_rev": op["expected_rev"], "result_status": doc["status"], "synthetic": True}
        doc.setdefault("industrial_operations", {})[op["operation_id"]] = record
        doc["source_operation_id"] = op["operation_id"]
        doc["payload_hash"] = op["payload_hash"]
        r = self.client.put(quote(op["target_id"], safe=""), json=doc)
        if r.status_code == 409:
            raise Conflict("business CAS conflict; reconcile same operation")
        r.raise_for_status()

    def close(self):
        self.client.close()
