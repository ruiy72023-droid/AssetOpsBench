# P00/P01 compatibility (2026-11-03, Asia/Shanghai)

| Component | Measured result | Scope / limitation |
|---|---|---|
| Hardware | H1: RTX3090 24GiB x1; cgroup 32GiB / 16 cores | H2 absent; no NCCL/DDP result |
| Host | Ubuntu20.04, glibc2.31, kernel4.4, driver535.261.03 | No system upgrade; old-kernel risk retained |
| CUDA | torch2.5.1+cu121, sm86, actual BF16 backward passed | 1.7B BF16 LoRA 8192-token / 20-update stability + save/reload passed (diagnostic only) |
| App | Python3.13.12, MCP1.30.0, pip check passed | mcp2.3.0 failed FastMCP import; <2 bound added |
| App installation | /opt/industrial-envs/env-app | Overlay ephemeral; reconstruction requires lock file |
| Train probe | /opt/industrial-envs/env-train | Reuses old read-only site-packages; not a final independent training environment |
| CouchDB | Real 3.5.0 extracted binary, loopback15984 | Overlay data; process crash tests only, Pod survival unverified |
| Workspace storage | NFSv4 soft; replace-existing EIO reproduced | SQLite rejects NFS; WAL never enabled |
| Model APIs | Exact E/T/J IDs; native tools+JSON+SSE passed | 8192 output accepted; all three models accepted reported input + requested output >32768 |
| Native MCP | IoT12/FMSR3/WO15 exported schemas | Extensions must use exact names; write tool is generate_work_order |
| Native data | Chiller 6, MAIN, no known manufacturer/model; pump failure catalog | Chiller 6 is not relabelled as a Daikin virtual asset |
| Route A slice | 91 concentrated checks passed (47 upstream +44 project), including actual CouchDB/SQLite and single-parent-approved simulation sequence | Workorder/control slices validated; complete P03/P04, close evidence boundary and reset still pending |

The native planner/executor algorithms remain unchanged. agent/__init__.py now imports unrelated SDK runners lazily. Baseline launch scripts use explicit app imports and project service configuration because MCP filters child environment variables. The baseline exposes only read tools; the separate P01 tool smoke verifies sandbox creation.

Evidence: artifacts/industrial/p00_20261103/, p00_gpu_20261103/, api_probe_20261103/, api_streaming_20261103/, mcp_smoke_20261103_fixed/, p01_tests_20261103/, route_a_20261103/. Earlier failures remain in their original run directories/logs. uv.lock is upstream history and has not been re-resolved; use env-app-final.lock.txt for this measured slice.

SQLite network-storage constraints follow https://www.sqlite.org/useovernet.html . CouchDB binary package source follows https://docs.couchdb.org/en/stable/install/unix.html . Test success on local overlay does not establish durable production service readiness.
