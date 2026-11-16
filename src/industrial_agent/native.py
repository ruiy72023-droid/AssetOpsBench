"""Upstream MCP discovery and smoke calls; all business data is run-isolated."""
from __future__ import annotations

from contextlib import AsyncExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .api_config import MODELS
from .audit import ROOT, save, stamp


def service_config():
    p = Path(os.getenv("INDUSTRIAL_SERVICE_CONFIG", "/opt/industrial-services/service.json"))
    if not p.is_file():
        raise RuntimeError("project CouchDB service is not configured")
    return json.loads(p.read_text())


def namespace(run_id):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,63}", run_id):
        raise ValueError("invalid run_id")
    return "industrial_" + run_id + "_"


def server_environment(run_id):
    config = service_config()
    prefix = namespace(run_id)
    env = dict(os.environ)
    env.update(PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
               COUCHDB_URL=config["url"], COUCHDB_USERNAME=config["username"], COUCHDB_PASSWORD=config["password"])
    for k, v in {"IOT_DBNAME": "iot", "ASSET_DBNAME": "asset", "WO_DBNAME": "workorder",
                 "FAILURE_MODE_DBNAME": "failure_mode", "FAILURE_CODE_DBNAME": "failure_code"}.items():
        env[k] = prefix + v
    return env


def unwrap(result):
    if result.structuredContent:
        return result.structuredContent
    text = "\n".join(c.text for c in result.content if c.type == "text")
    try:
        return json.loads(text)
    except ValueError:
        return {"text": text}


def launch_native(name):
    from importlib import import_module
    os.environ.update(server_environment("baseline_20261103"))
    os.environ["AOB_READONLY"] = "1"
    mod = import_module(f"servers.{name}.main")
    if name == "fmsr":
        for tool in ["generate_failure_modes", "add_failure_modes"]:
            mod.mcp.remove_tool(tool)
    mod.main()


def business_value(data):
    while isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    return data


def initialize_baseline(output, run_id="baseline_20261103"):
    """Non-destructive project loader; never call upstream force/reset helpers."""
    from couchdb import loader
    base = ROOT / "src/couchdb/scenarios_data/default"
    manifest = json.loads((base / "manifest.json").read_text())
    c = service_config()
    prefix = namespace(run_id)
    result = []
    with httpx.Client(auth=(c["username"], c["password"]), trust_env=False, timeout=300) as client:
        def request(method, path, **kwargs):
            r = client.request(method, c["url"] + "/" + path, **kwargs)
            r.raise_for_status()
            return r.json()
        meta = prefix + "metadata"
        r = client.put(c["url"] + "/" + meta)
        if r.status_code not in (201, 202, 412):
            r.raise_for_status()
        for key in ["asset", "iot", "failure_mode", "failure_code", "workorder"]:
            db = prefix + key
            cfg = loader.collection_config(key)
            docs = loader._collect_docs(key, manifest[key], cfg, str(base))
            transform = loader._transform_for(key)
            docs = [loader._normalise(d, key, cfg, transform) for d in docs]
            for doc in docs:
                if "_id" not in doc:
                    doc["_id"] = key + ":" + hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()
            digest = hashlib.sha256(json.dumps(docs, sort_keys=True).encode()).hexdigest()
            marker = client.get(c["url"] + "/" + meta + "/" + key)
            if marker.status_code == 200:
                if marker.json()["fixture_hash"] != digest:
                    raise ValueError("existing baseline fixture differs: " + key)
                result.append({"db": db, "status": "reused_without_initialization", "fixture_hash": digest})
                continue
            if marker.status_code != 404:
                marker.raise_for_status()
            r = client.put(c["url"] + "/" + db)
            if r.status_code not in (201, 202, 412):
                r.raise_for_status()
            if cfg.get("design_doc"):
                design = json.loads((ROOT / "src/couchdb" / cfg["design_doc"]).read_text())
                existing = client.get(c["url"] + "/" + db + "/" + design["_id"])
                if existing.status_code == 404:
                    request("PUT", db + "/" + design["_id"], json=design)
                else:
                    existing.raise_for_status()
                    if existing.json()["validate_doc_update"] != design["validate_doc_update"]:
                        raise ValueError("baseline design differs")
            for fields in cfg.get("indexes", []):
                request("POST", db + "/_index", json={"index": {"fields": fields}, "type": "json"})
            for i in range(0, len(docs), 500):
                batch = docs[i:i + 500]
                response = request("POST", db + "/_bulk_docs", json={"docs": batch})
                for item, doc in zip(response, batch, strict=True):
                    if item.get("error") == "conflict":
                        stored = request("GET", db + "/" + doc["_id"])
                        stored.pop("_rev", None)
                        if stored != doc:
                            raise ValueError("partial baseline differs; refusing overwrite")
                    elif item.get("error"):
                        raise ValueError("baseline bulk insert failed: " + item["error"])
            request("PUT", meta + "/" + key, json={"fixture_hash": digest, "count": len(docs), "at": stamp()})
            result.append({"db": db, "status": "initialized", "count": len(docs), "fixture_hash": digest})
    save(output, {"run_id": run_id, "collections": result, "durability": c["durability"]})
    return result


async def mcp_smoke(output_dir, run_id="baseline_20261103"):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    env = server_environment(run_id)
    schemas, calls = {}, []
    async with AsyncExitStack() as stack:
        sessions = {}
        for name in ["iot", "fmsr", "wo"]:
            params = StdioServerParameters(command=sys.executable, args=["-m", f"servers.{name}.main"],
                                           cwd=str(ROOT), env=env)
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            sessions[name] = session
            listing = await session.list_tools()
            schemas[name] = [t.model_dump(mode="json") for t in listing.tools]
        save(output_dir / "tool_schemas.json", schemas)

        async def call(server, tool, args):
            if tool not in {t["name"] for t in schemas[server]}:
                raise ValueError("tool absent from actual discovery: " + server + "." + tool)
            r = await sessions[server].call_tool(tool, args)
            data = business_value(unwrap(r))
            row = {"at": stamp(), "server": server, "tool": tool, "arguments": args,
                   "mcp_is_error": r.isError, "data": data,
                   "business_error": data.get("error") if isinstance(data, dict) else None}
            calls.append(row)
            with (output_dir / "calls.incremental.jsonl").open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            return data

        assets = await call("iot", "asset_ids", {"site_name": "MAIN"})
        if "Chiller 6" not in json.dumps(assets):
            save(output_dir / "tool_calls.json", calls)
            return {"status": "blocked", "reason": "explicit asset mapping missing", "tools": {k: len(v) for k,v in schemas.items()}}
        await call("iot", "asset_detail", {"site_name": "MAIN", "asset_id": "Chiller 6"})
        await call("iot", "history", {"site_name": "MAIN", "asset_id": "Chiller 6",
            "start": "2020-06-01T00:00:00", "end": "2020-06-01T01:00:00", "limit": 10})
        await call("fmsr", "get_failure_modes", {"asset_class": "pump"})
        await call("fmsr", "get_failure_modes", {"asset_class": "Chiller"})
        await call("wo", "list_workorders", {"site_id": "MAIN", "asset_num": "Chiller 6"})
        wonum = "INDUSTRIAL_P01_SMOKE"
        previous = await call("wo", "get_workorder", {"wonum": wonum, "site_id": "MAIN"})
        if isinstance(previous, dict) and previous.get("error"):
            if "not found" not in previous["error"].lower():
                save(output_dir / "tool_calls.json", calls)
                return {"status": "blocked", "reason": "workorder lookup unavailable"}
            await call("wo", "generate_work_order", {"description": "P01 native tool verification (project sandbox)",
                "asset_num": "Chiller 6", "site_id": "MAIN", "wonum": wonum,
                "aob_source": {"project": "industrial", "run_id": run_id, "synthetic": True}})
        final = await call("wo", "get_workorder", {"wonum": wonum, "site_id": "MAIN"})
        c = service_config()
        with httpx.Client(auth=(c["username"], c["password"]), trust_env=False, timeout=300) as client:
            r = client.get(c["url"] + "/" + namespace(run_id) + "workorder/wo:MAIN:" + wonum)
            r.raise_for_status()
            document = r.json()
        assert document["assetnum"] == "Chiller 6" and document["aob_source"]["run_id"] == run_id
        save(output_dir / "created_workorder.json", document)
    save(output_dir / "tool_calls.json", calls)
    expected_negative = lambda c: c["tool"] == "get_failure_modes" and c["arguments"]["asset_class"] == "Chiller" or c["tool"] == "get_workorder" and "not found" in str(c["business_error"]).lower()
    errors = [c for c in calls if (c["mcp_is_error"] or c["business_error"]) and not expected_negative(c)]
    result = {"status": "passed" if not errors else "failed", "tools": {k: len(v) for k,v in schemas.items()},
              "calls": len(calls), "asset_mapping": {"asset_id": "Chiller 6", "site_id": "MAIN", "model": None},
              "catalog_note": "native pump synthetic catalog only; chiller absence is a negative control",
              "database_initialized_again": False, "workorder_verified_in_couchdb": bool(final)}
    save(output_dir / "summary.json", result)
    return result


async def native_baseline(output_dir, run_id="baseline_20261103"):
    """Run the untouched native planner/executor, using its public backend seam."""
    from agent.plan_execute.runner import PlanExecuteRunner
    from llm.base import LLMBackend, LLMResult
    from .provider import Provider
    from dataclasses import asdict
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    env = server_environment(run_id)
    os.environ.update(env)
    # Upstream Path launcher invokes 'python'; place the known app interpreter first.
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    os.environ["AOB_READONLY"] = "1"
    os.environ["AGENT_TRAJECTORY_DIR"] = str(output_dir.resolve() / "native_trajectories")

    class Backend(LLMBackend):
        def __init__(self, trace):
            self._model_id = MODELS['experts']
            self.provider = Provider(self._model_id, trace)
            from .config import load_budget
            self.budget,self.budget_source=load_budget()
            self.scope='native:'+str(Path(trace).resolve())
            self.spending_control=None
            self.tokens=0

        def generate_with_usage(self, prompt, temperature=0.0):
            from .spending import require_task_envelope
            from .api_sizing import input_bytes
            from .api_config import API
            from .budget import BudgetExhausted
            if self.spending_control is None:self.spending_control=require_task_envelope(self.budget,task_scope=self.scope)
            messages=[{"role":"user","content":prompt}]
            body={'model':self._model_id,'max_tokens':self.provider.max_tokens,'stream':False,'temperature':temperature,**API['generation']}
            if (self.provider.calls>=self.budget['limits']['api_calls']
                    or self.tokens+input_bytes(messages,body)+self.provider.max_tokens>self.budget['limits']['input_plus_output_tokens']):
                raise BudgetExhausted('native task shared API/token envelope exhausted; no retry or expansion')
            message, usage = self.provider.chat(messages,temperature=temperature,_purpose='native_baseline',_task_scope=self.scope)
            if usage is None:
                raise RuntimeError("native baseline requires reported usage; unknown retained in API trace")
            self.tokens+=usage['total_tokens']
            return LLMResult(message.get("content") or "", usage["prompt_tokens"], usage["completion_tokens"])

        def generate(self, prompt, temperature=0.0):
            return self.generate_with_usage(prompt, temperature).text

    tasks = [
        ("asset_inventory", "List the exact asset IDs registered at site MAIN. Use the asset registry, do not choose a different site."),
        ("history", "Read the first 5 historical observations for asset Chiller 6 at site MAIN during 2020-06-01T00:00:00 to 2020-06-01T01:00:00. Do not infer physical units or faults."),
        ("failure_catalog", "List the stored failure modes for asset class pump using the failure catalog. Do not generate new failure modes."),
    ]
    rows = []
    for name, question in tasks:
        backend = Backend(output_dir / f"{name}.api.jsonl")
        servers = {n: ROOT / "scripts/industrial" / f"mcp_{n}.py" for n in ["iot", "fmsr", "wo"]}
        runner = PlanExecuteRunner(backend, server_paths=servers)
        try:
            result = await runner.run(question)
            data = asdict(result)
            errors = []
            for step in data["trajectory"]:
                if step.get("error"):
                    errors.append(step["error"])
                try:
                    content = business_value(json.loads(step.get("response", "")))
                    if isinstance(content, dict) and content.get("error"):
                        errors.append(content["error"])
                except ValueError:
                    pass
            save(output_dir / f"{name}.trajectory.json", data)
            row = {"task": name, "question": question, "status": "tool_execution_passed" if not errors and data["trajectory"] else "failed",
                   "business_errors": errors, "requests": backend.provider.calls,
                   "native_success_is_not_business_validator": True}
        except Exception as e:
            row = {"task": name, "question": question, "status": "failed", "error_kind": type(e).__name__,
                   "error": str(e), "requests": backend.provider.calls}
        finally:
            from .spending import release_task_envelope
            release_task_envelope(backend.spending_control,backend.scope)
        rows.append(row)
        save(output_dir / f"{name}.summary.json", row)
    save(output_dir / "summary.json", rows)
    return rows
