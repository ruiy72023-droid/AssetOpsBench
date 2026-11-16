"""Read-only, reproducible environment and upstream-interface evidence."""
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]


def stamp():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # NFS on this host rejects atomic replacement of existing paths. Evidence
    # files use new run directories; do not silently replace old evidence.
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def command(args, timeout=30):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return {"argv": args, "returncode": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"argv": args, "error_kind": type(e).__name__}


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def doctor(output):
    gpu = command(["nvidia-smi", "--query-gpu=index,uuid,name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    count = len(gpu.get("stdout", "").strip().splitlines())
    packages = {}
    for p in ["torch", "transformers", "peft", "trl", "accelerate", "bitsandbytes", "mcp", "httpx", "pydantic", "couchdb3", "litellm"]:
        try:
            packages[p] = importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError:
            packages[p] = None
    v1mem = _read("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    quota = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    data = {
        "recorded_at": stamp(), "cwd": os.getcwd(), "root": str(ROOT),
        "python": sys.executable, "python_version": sys.version,
        "kernel": platform.release(), "glibc": platform.libc_ver(),
        "hardware_profile": "H2_candidate" if count == 2 else "H1" if count == 1 else "other_or_unavailable",
        "gpu": gpu, "topology": command(["nvidia-smi", "topo", "-m"]),
        "cgroup": {"v1_memory_bytes": v1mem, "v1_cpu_quota": quota, "v1_cpu_period": period,
                   "cpu_cores": int(quota) / int(period) if quota and period and int(quota) > 0 else None,
                   "v2_memory_max": _read("/sys/fs/cgroup/memory.max"), "v2_cpu_max": _read("/sys/fs/cgroup/cpu.max"),
                   "current_memory_bytes": _read("/sys/fs/cgroup/memory/memory.usage_in_bytes"),
                   "swap": _read("/proc/swaps")},
        "mount": command(["findmnt", "-T", str(ROOT), "-o", "TARGET,SOURCE,FSTYPE,OPTIONS"]),
        "disk": command(["df", "-h", str(ROOT), "/dev/shm", "/opt"]),
        "git_head": command(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "git_branch": command(["git", "-C", str(ROOT), "branch", "--show-current"]),
        "git_changes": command(["git", "-C", str(ROOT), "status", "--porcelain", "-uno"]),
        "packages": packages, "pip_check": command([sys.executable, "-m", "pip", "check"]),
        "runtimes": {p: shutil.which(p) for p in ["docker", "podman", "couchdb", "erl"]},
        "secrets": {"PARATERA_API_KEY_configured": bool(os.getenv("PARATERA_API_KEY")),
                    "controlled_key_file_exists": Path("/opt/data/private/.config/zhipu/api_key").is_file()},
        "storage_gate": "NFS_soft_not_approved_for_live_sqlite; local_overlay_is_ephemeral",
        "h2_passed": False,
    }
    save(output, data)
    return {"output": str(output), "hardware_profile": data["hardware_profile"], "pip_check": data["pip_check"].get("returncode")}


def audit_upstream(output):
    files = ["pyproject.toml", "src/agent/runner.py", "src/agent/plan_execute/executor.py",
             "src/agent/plan_execute/runner.py", "src/mcphub/__init__.py", "src/couchdb/init_data.py",
             "src/couchdb/loader.py", "src/servers/wo/main.py", "src/servers/wo/workorders.py",
             "src/servers/wo/couch.py", "src/servers/iot/main.py", "src/servers/fmsr/main.py"]
    evidence = []
    for name in files:
        raw = (ROOT / name).read_bytes()
        row = {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}
        if name.endswith(".py"):
            tree = ast.parse(raw)
            row["functions"] = [{"name": n.name, "line": n.lineno,
                "signature": ast.unparse(n.args), "doc": ast.get_docstring(n)}
                for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        evidence.append(row)
    data = {"recorded_at": stamp(), "upstream_head": command(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
            "files": evidence, "semantic_findings": {
                "create": "MCP exposes wonum and aob_source; stable wo:{SITE}:{WONUM}; duplicate PUT causes conflict, not verified historical success",
                "assign": "appends wplabor on each call; no operation-id deduplication",
                "status": "approve/close/cancel overwrite status; no transition guard",
                "reset": "init_data force=True rebuilds each collection; reset default can drop all non-system databases; DO NOT use for this extension",
                "native_executor": "tool business errors embedded in content may still yield StepResult.success=True; independent validation required"}}
    save(output, data)
    return {"output": str(output), "files": len(evidence)}
