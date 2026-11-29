# 2026-11-24 工具契约、专家交接与原生组件适配

## 2026-11-25 接续修订

- 普通委派仍只要求业务目标。专家可以用 `read_evidence_catalog` 翻页取得当前来源的 `read_reference.source_ref`，再用 `read_evidence` 读取所需原文。目录和原文的交付分别登记。无效的原文引用参数返回 `INVALID_SOURCE_REFERENCE` 和结构化的纠正信息。
- 每份设备草案的 `proposal_ref.proposal_id` 使用由该草案哈希派生的 `plan_…`。协调者只能选择 `ready_proposals` 的真实 ID。旧草案 ID 即使在新草案就绪后再次出现，也返回原回执和当前工单。向底层审批入口提交前再次核对所选草案的哈希。
- `wait_external` 将请求的 1—3 tick 作为一次调用的上限。每推进 1 tick 都读取调度器状态与实际反馈。待生效操作发生变化或反馈窗口无需再推进时提前返回 `ticks_advanced`。例如两 tick 后生效的停机即使请求等待三 tick，也在第二 tick 返回供核验同一操作。`collect_recovery_window(max_ticks=3)` 继续负责读取恢复证据并尝试签发证书。

沿用 11 月 24 日的离线回归范围，并新增旧设备草案重放和仅目标委派下的目录分页测试，共 172 项通过。最后调整目录交付登记后，19 项 v4 专项再次通过。下节的 170 项验收和源码清单对应 11 月 24 日的工作区快照。11 月 25 日的改动仍在当前分支工作区，v4 的真实模型基线和教师采集尚未开始。

## v4：引用快照、协调者纠错与草案状态（11 月 24 日验收）

协议升级为 `system_goal_agents_v4_20261124`。本次按用户要求修复v3真实失败；旧九项和教师运行包、授权、失败、停止标志及冻结源副本保留。没有重开旧execute，没有新增真实模型基线、教师采集、独立付费审阅或训练。以下行为由脚本模型和隔离真实领域服务验证，不代表新模型成功率。

### 委派、引用示例与结构化纠错

普通委派仅要求 `goal`。提示中明确示例 `delegate_monitoring({"goal":"读取当前报警和运行数据"})`；专家自行读取所需原文或历史报告。`source_refs`、`report_refs`仍可按需显式交付，均为可选项。提示同时解释evidence、feedback、asset、source和report引用的区别，并在实际请求中提供使用本任务真实引用的 `reference_examples`，避免要求模型照抄虚构示例ID。

仅将实际返回的 `read_reference.source_ref` 放入 `source_refs`；仅将已接受报告的 `report_ref` 放入 `report_refs`。参数Schema校验类型、前缀、重复、数量和实际已发布枚举；服务端再次校验任务内身份与版本。错误以JSON对象给出错误码、具体参数位置、错误值、可用原文引用／报告引用及“省略引用、仅委派目标”的方式。不得通过修改前缀、替换模型参数或解析报错字符串来伪造合法引用。另一专家的报告交付仍不等于原文交付。

### 不可变原文与证据版本

检索分数、召回排名、`project_lexical_overlap`及检索算法版本保存在查询结果的 `matches[].retrieval_metadata` 中，不参与原文证据身份。原文、来源、适用条件及其核验结果仍保留在证据内容中。

`state.sqlite/source_evidence_versions`追加保存每个检索原文和独立查询回执的证据版本及完整记录哈希；相同查询的每次调用有独立回执身份。任务快照中的 `evidence`保持最新版本索引，以继续触发原有来源失效和批准撤销规则。任务journal的 `source_snapshots`保存已发布引用对应的不可变记录；引用发布审计给出snapshot_key/hash。读取实际使用该快照并校验记录哈希、内容哈希与版本，不再返回后来被覆盖的对象。

同一原文的查询分数从3变2，不会使原引用失效，也不会覆盖其首次记录。真实原文或适用版本变化仍拒绝旧引用作为当前依据，原来的快照保留用于审计；依赖旧来源的报告／方案仍按原规则失效。没有取消哈希校验，也没有继承其他角色的已读标志。

### 处置建议、真实草案与已执行历史

服务端根据本次委派实际产生且通过校验的草案计算交接类型，报告中的自由文本不能自行声明存在真实草案：

- `handoff.kind=advice_only`，`proposal_ref=null`：只有专家报告或处置建议，没有本次可提交的真实草案。
- `handoff.kind=draft_prepared`，携带真实 `proposal_id` 和 `proposal_hash`：草案已准备、业务效果尚未发生，等待协调者决定是否提交审批。最终仍以当前 `ready_proposals` 为准。

协调者输入和工具反馈分别展示 `ready_proposals`、`unready_proposals`、`executed_proposal_history`；不再以混合的current_proposals列表同时展示待批和已执行对象。历史自动视图只给操作／回执引用，选中历史草案时返回相应完整执行回执及当前真实工单，避免每轮重复携带全部回执正文。

`request_approval`仅在当前存在待审批草案时提供，其ID枚举限定为这些草案。旧ID或已执行草案的错误反馈携带 `PROPOSAL_ALREADY_EXECUTED`、原执行回执、现有工单以及 `new_effect=false`。没有草案则返回 `NO_READY_PROPOSAL`，明确文字建议不是可审批对象。批准建单与工单WAPPR→APPR业务变更仍是两个动作，程序不代替协调者选择下一业务步骤。

### 有界等待与恢复采样

协调者的 `wait_external`仅允许1—3 tick。`wait_context`区分本任务确实仍在调度器等待生效的操作、已不再等待但网关缓存尚需核验的操作，以及可采集不同时刻正常反馈的运行状态。

停机且没有待生效操作，或当前异常不能靠时间解决时，返回 `WAIT_CANNOT_SATISFY_CURRENT_CONDITIONS`，不推进时间。已经获批的延迟操作仍可以短步推进，随后核验同一operation；缓存中的submitted不自动构成继续等待的理由。内部可信调度器仍支持原有范围，不改写旧100tick轨迹。

继续复用 `collect_recovery_window(max_ticks=3)`：真实读取状态、验证反馈，每次至多推进1tick，得到证书或确认窗口不合格就返回。没有维修、调参或启动的自动补充动作，也不会把检查成功或时间推进当成恢复。

### 两次协调调用与16步图余量

协调者内部改为 `return_direct=False`配合“有效高层选择后结束”的条件路由；参数错误或未知工具返回结构化反馈，允许本次初次调用后再纠正一次。配置为 `coordinator_calls_per_decision=2`、`coordinator_graph_recursion_limit=16`。两次均无效时返回 `COORDINATOR_CORRECTION_EXHAUSTED`，保留错误；任务总协调调用预算仍为60，全部实际调用照常记账。多个高层工具同时提出时不选择其中一个代执行，而是返回错误。

专家仍是接受报告后才结束，原8次委派调用预算不变。16仅是图节点执行余量，不是增加16次模型或业务动作，也没有放开无限纠错。新内部纠错反馈纳入独立审阅公开投影。

### 第9项的实证解释与验收入口

旧记录在 `artifacts/industrial/system_agents_20261120/v3_execution_20261124/base_dev9/case_09`。检查后的真实协调输入已经包含STOPPED、已证实污垢、`already_executed`检查方案，以及未满足的目标设定值、恢复证书、完工工单。模型随后先重复审批检查方案，再等待100tick，继而委派“确认实际恢复”，并把 `e_…`证据ID填进source_refs。日志没有显示程序把src转换为evidence ID；这是模型输出的类型混用。内部4步上限此前还丢失过一次合法纠正，但不能将后续全部错误单独归因于它。v4通过明确交接类别、当前待批枚举、等待上下文、类型校验及一次纠正共同处理这些问题。

最终相关回归 **170 passed / 0 failed**，`git diff --check`通过。冻结277份运行源及190份测试源，源哈希在回归完成后再次核验一致。两个旧断言在同内联配置的冻结v3上也复现失败，原件和对照日志保留；测试已对齐既有机器事实规范化和显式原文读取合同，生产诊断规范化函数及旧专家循环逐字节未改。

验收工件：`artifacts/industrial/system_agents_20261124/contract_revision_v4/`。保留最终pytest日志／JUnit、源哈希和旧工件一致性核验。工程测试不计入教师示范，不作为SFT数据或模型提效证据。

## v3：前轮修改与验收记录

协议：`system_goal_agents_v3_20261124`。本轮按用户逐项意见实施代码修改及工程验收；没有运行新的真实模型基线、教师采集、外部语义审阅或训练。旧 operation、grant、STOP、原始失败及冻结源码保持原件，不重开旧 execute。

## 本次行为

- 模型侧用不透明的 `read_reference.source_ref` 读取原文，服务端在任务 journal 中保存对应证据 ID、证据哈希和来源版本。目录及检索结果分别标明 `source_content_hash` 与 `evidence_hash`；旧原始证据不改写。错误返回原生 `{success,error,error_code}` 信封和结构化 `details`，不从报错文字提取 JSON。来源确实变化仍抛 Conflict。
- 草案工具明确返回 `draft_prepared`、`business_effect_applied=false`、`next_actor=coordinator` 及真实 `proposal_ref`。专家仍只能拟案；协调者决定提交精确审批，现有网关执行。工单每次一个真实业务变更，禁止猜未来工单 ID。
- 专家提交工具不再无条件 return_direct。LangChain before_model 条件路由只在报告接受后结束；拒绝报告保留原工具反馈，在同一委派的剩余 8 次模型预算内纠正。图递归上限独立覆盖中间件节点，不能代替或重置模型调用预算。关键事实错误明确拒绝；无关格式错误可按既有规则部分接受，且准确标明拒绝内容。
- `model_content_delivered` 逐实际模型请求记录接收角色、委派、证据版本及交付类型：original、report、catalog 或 segment。工具准备和目录曝光不算原文交付；只有实际发送且获得响应的完整有效输入才登记。协调者的读取不会继承给专家。委派可显式选择 `source_refs` 与 `report_refs` 交付；不自动塞入全部历史。
- 纯业务报告用当前业务依据及所需回执/证书支持本次事务；历史诊断通过已接受的不可变报告 `historical_report_refs` 引用。报告必须实际交付给接收者；其交付不能替代原文，也不能为新诊断断言提供伪造的已读身份。新增诊断仍按本次原文及真实检查校验。
- 未知检查结果的固定计划不能提前接上清洗或调参。先执行检查，模型再依据真实发现拟定下一方案；程序不补维修步骤。清洗要求当前任务实际检查证实污垢/阻塞（含部分污垢），检查类型、资产、操作、来源哈希及配置身份均校验；参数观察不等于污垢。计划审批与首次执行前重新核验。

## 8192 与完整请求容量

普通反馈及旧检索内联配置上限改为 **8192 UTF-8 字节**。显式原文读取不受普通反馈摘要上限影响：完整原文在能容纳的下一次请求中交付一次，后续历史留引用。

完整请求仍受 128000 字节上限，以及本地真实 tokenizer 的输入 tokens + 输出预留约束；这些与 GPU 显存或训练硬件不同。本轮不改变模型窗口、输出预留、任务预算、远端传输上限和推理字段。

若完整原文装不下，实际模型输入收到 `RECORD_EXCEEDS_REQUEST_CAPACITY`（success=false），附稳定 `record_hash` 及 `read_record_segment` 参数，不冒称读取成功。分段每页至多 8192 UTF-8 字节，offset 明确以 Unicode 字符计数，不切坏中文或 emoji；拼接可精确重建原始 canonical JSON。来源版本变化拒绝；同一接收者完整接收全部范围后才登记原文交付。有效工具调用配对及必需 reasoning_content 保持原样；连错误反馈都装不下时停止委派，不发送、不静默裁剪、不重新发明预算。

## 原生 AssetOpsBench 的实际复用

| 部件 | 接入方式 |
| --- | --- |
| WO 只读查询 | 调用原生 `servers.wo.workorders.list_workorders`，按原生排序和分页格式返回；为现有 CAS 合同权威补读 `_rev`。不采用原生直接状态变更替代审批与恢复验证。 |
| 工具返回协议 | 直接复用 `servers.wo.envelope`，扩展结构化错误 details。 |
| Agent 接口 | 保持当前标准 LangChain create_agent、工具消息配对与 LangGraph，补条件退出及交接，不另启 DeepAgent/其他 SDK 主线。 |
| 轨迹模型及持久化 | 使用原生 ToolCall/TurnRecord/Trajectory 与 persist_trajectory；增加显式目录、来源元数据及独占写选项。保存请求 ID、角色、委派与原始 reasoning 引用。实际交付错误优先于尚未交付的原始工具输出，未解析参数原样标明，不修复成合法动作。 |
| 离线评测 | 注册 `industrial_raw_state` 与 `industrial_complete`，使用原生 Evaluator、ScorerResult、报告及 Agent/模型目录组织。程序结果重新从 raw 状态/回执计算；整条语义评分只消费已保存且来源绑定的独立审阅，缺失审阅保持未接受，不调用模型。 |
| 任务运行器 | 新运行逐项导出原生兼容轨迹；导出故障单独记录并按工程停止封存。普通质量失败继续、工程/未知/用户停止即停的规则保留。 |

离线命令（使用已配置应用解释器与 LangChain 依赖）：

```bash
PYTHONPATH=src python scripts/industrial/evaluate_system_operation.py \
  --operation artifacts/industrial/system_agents_20261120/repair_v2_1/base_dev9_frozen \
  --output /tmp/assetops-offline-new-output
```

可用 `--review` 读取已有独立整条审阅。输出目录必须新建；源 operation 不改写。未启动项单独统计，不把一项尝试写成完整 0/9。

没有直接采用原生 close_workorder 的宽松状态更新、默认 LLM judge 的 8000 字符轨迹截断或已禁用的 chiller_triage。现有 IoT/FMSR 接入继续使用原领域路径。没有借用上游报告中的性能数值作为本项目结果。

## 评分及恢复

v3 使用 `normal_raw_state_v3_inspection_basis`，在原真实终态要求上增加实际清洗的先行检查依据核对；同一已批方案内合法的调参与清洗顺序均支持。旧轨迹无 v3 协议事件时保留旧评分版本，不回写历史结果。新旧版本不能拼成同协议九项评测。

后续真实执行须准备新的协议/源码/任务/预算 manifest；本轮只完成实现和离线工程验收，未准备或移植付费 grant。用户明确暂不考虑训练，本轮不启动 SFT/GRPO，不宣称训练数据已准入。

验收报告及源码清单保存于 `artifacts/industrial/system_agents_20261124/contract_revision_v3/`。工程测试采用隔离的本机 CouchDB、专用临时运行目录、真实网关及脚本模型；不是模型成功率或提效证明。

实际验收：系统与契约回归 **79 passed**；扩大领域/原生回归 **276 passed / 6 failed**。6 项失败全部为原生 `test_static_json_scorer` 的 CAR metadata 接口/评分不匹配，评分器与对应测试逐字节等同当前 HEAD，未被本轮修改；本项目新增评分器不调用该实现。完整失败报告保留，不声明仓库全量测试通过。最后两项交付/token 容量追加核验通过，`git diff --check` 通过。

测试使用已有 Python 3.13.12、LangChain 1.5.2 及持久化依赖；失效 venv 的解释器链接未改写。缺失的原生 tracing 测试依赖仅安装于 `/tmp/assetops-revision-20261124/` 的隔离目录（OpenTelemetry SDK/proto 1.45.2），未升级应用或训练环境。测试运行目录和 CouchDB 均在同一临时目录，端口16984；没有初始化、恢复或重置旧业务库。
