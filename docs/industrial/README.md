> 2026-11-16 接续：先读 [PROGRESS 当前状态](../PROGRESS.md) 和[最新交接](HANDOFF_20261115_REVIEW_DELIVERY.md)。当前归档1300条／离线视图1049条；统一17项、dev42、test、正式SFT未启动，正式4B指针不存在。下方原型、模型、环境及命令为历史实施记录，不直接作为当前启动指令。版本与证据边界见[本地版本管理说明](REPOSITORY_CHECKPOINT_20261116.md)。

> 2026-11-05更新：三个环境已迁到private内的独立Conda环境industrial-app/train/verl，安装依赖与GPU验收通过；当前采集继续旧环境，结束并备份后切换兼容路径。激活、新容器入口与数据库持久化边界见[PERSISTENT_ENVIRONMENTS](PERSISTENT_ENVIRONMENTS.md)。实时SQLite/CouchDB仍在本地，private保存资料和校验备份；以下较早检查点应以PROGRESS最新记录为准。

# 工业多 Agent：实施与恢复入口


实际仓库 `/opt/data/private/AssetOpsBench`，分支 `industrial/p00-p01-20261103`，上游起点 `e844f6468c6c68b328022e7ca8e31da140842cc7`。先读 [PROGRESS](../PROGRESS.md) 最新检查点和 [验收边界](ACCEPTANCE.md)；已有 baseline 和运行库不重新初始化。

## 已有实现

- P00/P01：H1 单3090实测；真实IoT/FMSR/WO MCP schema、读工具/创建读回和3个原生plan-execute任务。Qwen3-1.7B的BF16 LoRA/8192序列/20更新/重载仅是环境诊断，不是工业训练或提升。
- 路线A：本地SQLite快照/事件同事务、outbox、单写所有权、CouchDB单业务文档回执与副作用、CAS、unknown屏障、启动对账、同ID有界已知未提交重试。回执核验与模型选择核验分别记账，不宣称分布式exactly-once。
- 注册沙箱完整reset、代际归档、活动会话阻止reset；30fixture初始18/6/6分组及30/30 reset/确定性重放。不是30条策略终态全部通过，也不是正式冻结测试集。
- 仿真：持久队列/显式时钟，读取不推进时间，停机留态；父方案精确批准后连续停机/检查/清洗/启动。执行状态与恢复反馈分离。工单 WAPPR→APPR→INPRG→COMP，关闭须真实反馈验证器签发的当前证书与具体批准。
- 统一状态/动作、证据及引用、假设/依赖失效、等待恢复/取消/目标变化、待交接与显式接收。公开仿真规则与隐藏场景结果分离，不能用厂家手册证明合成阈值。
- RAG：官方08版PDF，32完整故障/表格单元；原文/表格可精确重建；适用过滤、BM25、指定Qwen3-Embedding-0.6B + RRF + Qwen3-Reranker-0.6B。24正例+6负例是初始开发诊断，20正例为标题，不代表泛化。当前32条资料核对已按用户确认结项，见 [核对表](RAG_REVIEW.md)。
- 四独立API Agent、原生工具循环、统一持久generous预算、run/resume已实现。只读/三专家草案/具体方案待审批/取消/资料缺口待交接已有实际API证据。维护闭环的最新最终状态以PROGRESS和独立原始数据库校验为准，旧预算耗尽失败保留。最终七类独立核验全部通过，见 continuation_20261103/online_final.json。

协调者原型与三专家均用PARATERA的精确 `Qwen3.8-Flash`；教师 `DeepSeek-V4-Pro-0813`、Judge `GLM-5.3`。T/J在消息传输修复后各3请求重新通过工具往返和JSON。上轮SSE/32K探测仍另存。价格未配置时费用为unknown，中断请求也不按零计。

## 环境和运行

```bash
cd /opt/data/private/AssetOpsBench
/opt/industrial-envs/env-app/bin/python scripts/industrial/start_couchdb.py --ephemeral
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m industrial_agent doctor --output artifacts/industrial/NEW_RUN/environment.json
```

app解释器 `/opt/industrial-envs/env-app/bin/python`（3.13），验证锁在 `configs/industrial/`。train/model解释器 `/opt/industrial-envs/env-train/bin/python`（3.10），目前只读复用旧site-packages；正式训练隔离环境尚未验收。上游uv.lock不代表本项目运行环境，不能在训练环境随意uv sync。

新建只读任务示例（新run_id；重复已有任务应resume）：

```bash
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m industrial_agent run --run-id env_my_query --kind query --message '只读查询SIM_CHILLER_01当前水流、报警及数据质量，不执行控制或工单写入。' --rag-device cpu
```

CPU检索已实测可用但较慢；`--rag-device cuda:0`仅在GPU已分配且没有训练争用时使用。`--allow-effects`由可信应用明确授予，新任务默认没有写权限。模型不能自己审批。

等待后的明确批准、取消与目标更新：

```bash
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m industrial_agent resume --run-id env_my_task --message '批准当前明确方案' --approve --rag-device cpu
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m industrial_agent resume --run-id env_my_task --message '取消任务' --cancel --rag-device cpu
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m industrial_agent resume --run-id env_my_task --message '改为只读' --new-goal '只查询当前状态' --kind query --rag-device cpu
```

批准绑定当前持久问题中的精确方案hash；草案不是执行授权。目标/权限更新撤销旧批准，历史操作不删除。控制已受理或已生效不能被取消文本回滚。对预算耗尽的历史测试不清零预算重新跑；修复版本用新的独立验收run，明确保留旧失败。

实际在线批次脚本 `scripts/industrial/run_api_demos.py` 显式使用合成用户审批，不能说成真实人工逐项审批。`validate_online.py`从原始CouchDB、SQLite和API日志独立核对，不依据模型答复判断完成。ScriptedBackend明确标记测试专用；LocalHTTPBackend仅有客户端合同测试，不表示本地指定协调模型服务已部署，也没有远程fallback。

回归：

```bash
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python -m pytest -q tests/industrial src/servers/wo/tests src/agent/tests/test_planner.py src/agent/tests/test_models.py
```

最新完整程序回归114项通过，见 `artifacts/industrial/continuation_20261103/regression_window_final.log`。旧失败代际和P00/P01证据均保留。

## 存储与恢复

`/opt/data/private` NFS soft挂载曾间歇出现EIO；终端cp/mv的成功路径作为临时规避，写后读回/hash核对，不把终端成功当作根治。SQLite拒绝NFS；实时SQLite和CouchDB仍在本地overlay，尚未验证Pod丢失自动恢复和可靠持久卷。

CouchDB3.5仅监听127.0.0.1:15984，凭据 `/opt/industrial-services/service.json`（0600，不入库）。启动脚本健康时复用，不清库。注册运行状态在 `/opt/industrial-runtime/runs/env_*/`，包括SQLite/outbox、API/工具轨迹、私有规范、时钟/RNG/反馈。reset只能用于明确注册的env_*沙箱，必须带相同run_id确认和稳定reset_id，并归档旧代际；不要对历史验收/API任务随意reset。

停止项目写进程后，分别保存新的不可变业务导出和本地运行/RAG恢复包：

```bash
/opt/industrial-envs/env-app/bin/python scripts/industrial/save_recovery.py --quiescent --output artifacts/industrial/NEW_COUCH_EXPORT
/opt/industrial-envs/env-app/bin/python scripts/industrial/save_runtime_checkpoint.py --quiescent --output artifacts/industrial/NEW_RUNTIME_EXPORT
```

导出不是跨库事务；运行包对SQLite使用backup API和integrity_check，NFS归档复制后核对SHA。最终导出路径以PROGRESS为准，旧recovery_final_20261103只代表上轮。

仅当本地业务数据已经丢失，重建服务后才从最近业务导出恢复：

```bash
/opt/industrial-envs/env-app/bin/python scripts/industrial/restore_recovery.py --snapshot artifacts/industrial/NEW_COUCH_EXPORT
```

运行包先验证归档及文件manifest，解包到本地临时目录。仅在目标运行数据确实丢失时恢复runs/RAG/源PDF，已有数据先比较，禁止覆盖。CouchDB导入生成的新_rev可能使旧待批方案失效；恢复后先对账和重读，陈旧授权不能绕过CAS。不把这些人工恢复步骤称为Pod级自动恢复。

固定权重持久副本 `/opt/data/private/industrial-models/`，包括1.7B环境诊断模型和两个0.6B检索模型。容器本地模型路径丢失时从已校验副本重建 `/opt/industrial-models`，避免重新下载。PDF不提交，完整文档及衍生原文只保存在私有生成工件。

P07–P15正式消融、教师数据、工业SFT/GRPO及提升结果未验收。上游planner/executor算法未改；项目护栏拦截不等于模型学会安全策略。

恢复包可先只读校验，不解包或覆盖：`/opt/industrial-envs/env-app/bin/python scripts/industrial/verify_runtime_checkpoint.py --snapshot artifacts/industrial/runtime_continuation_20261103`。带中文摘要与源文疑点标记的语料可显式用 `--rag-corpus /opt/industrial-rag/corpus_annotated_20261103.jsonl`；当前32条的核对状态为用户确认完成；旧语料仅为历史，现行默认使用v2配置。

## 官方资料阅读与当前RAG版本

现行入口统一读取 `configs/industrial/rag_v2.json`，默认语料 `/opt/industrial-rag/corpus_v2_20261103.jsonl`。官方原文保持不变，旧的厂家错误推断撤回；标记、条件、无答案状态及6.1.5读法见 [现行阅读说明](OFFICIAL_MANUAL_READING_20261103.md)。旧语料仅保存为历史；在线覆盖路径也需满足v2元数据，不能绕开条件检查。

如容器丢失，应先从 `artifacts/industrial/rag_corrections_20261103/corpus_v2.jsonl` 校验并恢复到配置指定本地路径，再启动worker；不能静默回退旧语料。`build_rag_corpus.py --schema-version v1 --annotations data/industrial/rag_annotations_zh.json` 可用于历史精确复建，现行默认构建v2，输出路径必须为新文件。
