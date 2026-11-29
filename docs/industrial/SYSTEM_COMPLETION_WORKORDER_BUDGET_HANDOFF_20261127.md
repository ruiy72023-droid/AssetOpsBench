# AssetOpsBench 流程修复交接

在 `/opt/data/private/AssetOpsBench` 中依次实现真实结果核验后的自动 `finish`、专用工单入口、本地协调器按真实 token 数预留预算。先做本地闭环回归，通过后冻结新的九项开发基线，在指定的 `tmux` 中后台运行。三项改动待实现。

## 接手时先核对基线

1. 在仓库根目录运行 `git status --short` 和 `git diff --stat`，读取现有修改后继续。最近一轮冻结的是工作区源码快照，已有未提交和未跟踪的实现及测试文件。用冻结清单中的源码哈希定位版本，避免仅凭 Git HEAD 判断三项改动是否已实现。 [冻结清单](../../artifacts/industrial/system_agents_20261120/v4_stage_handoff_20261126/base_dev9/manifest.json)
2. 对照批次 `system_988396c774404c18`。九项均跑完，程序评分 **2/9**，通过的是第 3、7 项。九项都拿到恢复证书，五项有 `COMP` 工单。第 1、8、9 项已经关单，缺正式任务终态。第 2 项停在 `INPRG`，第 4 项还没有工单，第 5 项停在 `APPR`，第 6 项停在 `WAPPR`。独立知识使用审阅在该批次的汇总中仍待完成。 [程序评分](../../artifacts/industrial/system_agents_20261120/v4_stage_handoff_20261126/base_dev9/summary.json) · [逐项复盘](../../artifacts/industrial/system_agents_20261120/v4_stage_handoff_20261126/base_dev9/baseline_result_review.json)
3. 第 1、8、9 项的归档曾用同版评分器做过一次内存复算。仅把副本的生命周期改为 `COMPLETED` 后，三项通过程序评分。原成绩仍为 **2/9**。新回归应从实际执行回执进入协调节点，验证程序能够自行落下终态。 [程序评分代码](../../src/industrial_agent/benchmark.py)

## 第一步 核验实际结果后自动执行 finish

**修改入口**在 `SystemAgents._coordinate`。审批执行后图会重新进入该节点，从存档恢复时也会进入正常决策流程。保留现有终态退出和待审批处理，在准备协调器请求或预留预算前检查维护任务是否已经确实完成。 [协调流程](../../src/industrial_agent/system_agents/graph.py)

1. 从当前运行态和真实回执取事实。逐项核验公开目标中的设定值、当前设备上的有效恢复证书、本任务授权并成功执行的 `close_workorder` 回执、对应工单的 `COMP` 状态，以及关单所用恢复证据与证书的匹配关系。用现有证书验证逻辑校验任务、设备、目标版本以及证书所绑定的实际样本。关单回执、工单身份和证书绑定从现有持久记录取得。 [快照及回执登记](../../src/industrial_agent/system_agents/domain.py) · [证书验证](../../src/industrial_agent/evaluation.py)
2. 对待审批请求、待生效或效果未知的操作，沿用各自的处理路径。完成条件的摘要为空只用于提示。发现普通业务缺口时，带上具体缺口继续协调。若证据、版本或真实操作效果发生冲突，按现有工程异常规则处理。以版本校验和现有状态更新机制处理检查后发生的状态变化。
3. 检查通过后走现有 `domain.control('finish')` 路径提交生命周期转换，并记录触发来源、工单 ID、关闭操作和证书引用。模型主动调用 `finish` 时，共用相同的维护完成条件，避免两个入口采用不同的验收口径。重复恢复或重新进入已完成节点时应直接退出，成功审计只对应一次实际终态转换。 [运行时完成入口](../../src/industrial_agent/runtime.py)

**验收。** 模拟第 1、8、9 项的真实关单交接，从批准准确草案到取得执行回执，再到 `COMPLETED`。断言终态写入后协调器没有再发生成请求。反例至少覆盖同设备的别张已关闭工单、失效或不匹配的证书、公开设定值未达标、待审批和效果未知。复跑已有审批边界用例，确认有效请求在第五次无进展的边界仍先进入审批节点，批准前工单为 `WAPPR`，批准后才进入 `APPR`。 [已有审批回归](../../tests/industrial/system_agents/test_system_agents.py)

## 第二步 让工单流转走专用入口

**修改入口**从 `DomainSession.snapshot` 的 `workorder_transitions`、`workorder_transition` 校验，以及图中的 `_decision_tools`、委派分发和专家工具范围开始。当前专用入口依赖已有工单，通用 `delegate_plan` 的工具描述和分发又允许起草业务转换。 [工单交接及草案目录](../../src/industrial_agent/system_agents/domain.py) · [工具定义及分发](../../src/industrial_agent/system_agents/graph.py)

1. 用真实工单身份和任务关联推导下一合法步骤。任务需要工单且尚无对应工单时提供创建入口，使用当前资产和任务关联，创建后从实际回执取得工单 ID。已有工单时按 `WAPPR → APPR → INPRG → COMP` 推导下一步，并带上工单 ID、当前状态及版本、允许动作、前置条件、必要回执与证书、现有草案引用。沿用实际业务权限和前置条件，允许工单待办与设备处置同时出现。 [工单规则](../../src/industrial_agent/runtime.py)
2. 有匹配的可审批草案时，直接展示真实草案并提供 `request_approval`。确实需要新建草案时，专用委派只暴露当前转换所需的业务动作和读取工具。分发、提交和审批时按各自现有边界重新检查身份、版本和草案哈希。过期调用返回当前转换、具体阻塞或已有草案，供协调器继续选择。
3. 通用 `delegate_plan` 用于仍有证据缺口、故障或其他设备处置待办的轮次。只剩工单流转时，本轮提供工单入口。设备和工单各有待办时，同时提供对应入口。直接调用或过期工具选择也要走相同的规则，可用性由当时的业务状态判断。
4. 纯工单报告以本次转换所需的事实和引用为限。历史诊断通过已验证报告或回执引用，新增 `verified_synthetic` 断言继续校验实际检查回执和 `verification_code`。如果草案的最小业务交接记录能由程序从现有字段完整校验，优先在同一步保存草案和已验交接记录，减少已保存草案因下一次专家请求未发出而卡住的情况。需专家补充的草案继续给出缺失字段，校验通过后才进入可审批列表。 [专家报告及证据校验](../../src/industrial_agent/system_agents/domain.py)

**验收。** 第 4 项覆盖创建工单，第 6 项覆盖 `WAPPR → APPR`，第 5 项覆盖 `APPR → INPRG`，第 2 项覆盖有效证书下的 `INPRG → COMP`。每个场景走到真实审批和执行回执，检查最终工单状态。另覆盖已有草案、工单版本过期、证书失效、只有工单待办时的通用委派，以及设备出现新缺口后恢复计划入口。 [已有阶段交接回归记录](../../artifacts/industrial/system_agents_20261120/v4_stage_handoff_20261126/base_dev9/regression/workorder_transitions.log)

## 第三步 本地协调器用真实 token 数预留预算

本地后端已用 `/tokenize` 检查输入加输出预留是否装得进窗口，累计预算路径目前仍以序列化 UTF-8 字节数估算输入。上轮最后一次协调请求的本地预检值如下，单位均为 tokens。 [本地预检](../../src/industrial_agent/backends.py) · [累计预算](../../src/industrial_agent/budget.py)

| 项目 | 请求前余额 | 真实输入 | 输出预留 | 按真实输入所需预留 |
| --- | ---: | ---: | ---: | ---: |
| 2 | 47,491 | 16,493 | 8,192 | 24,685 |
| 5 | 47,788 | 16,942 | 8,192 | 25,134 |
| 9 | 39,287 | 13,819 | 8,192 | 22,011 |

1. 沿 `_coordinate`、`MeteredChatModel`、本地后端到累计计量器检查请求组装。让协调器的预算预留复用**该次实际发送请求**的分词结果。工具定义、模板、纠错或精简后的消息都要纳入。同一有效请求可复用当次结果，请求变化后重新分词。每次预留使用真实输入加该次最大输出，仍独立做窗口校验。 [模型适配器](../../src/industrial_agent/system_agents/models.py)
2. 成功响应按报告的真实输入和输出结算。请求确认未发送时退回已记的预留。已发送但用量未知时，沿用现有计量和停查语义。远程专家维持请求字节上限与原有保守预留，窄工单任务优先精简与本次转换无关的材料。
3. 预算不足反馈余额、所需预留和请求是否发出。能明显减小请求且本轮仍有调用额度时，在现有额度内对同一目标纠正一次。确实无法预留时，按现有流程使用能推进的本地工具或留下明确阻塞。保留原有限额及计数口径。首轮用本地 **40,960 总窗口、8,192 输出、动态 YaRN**，专家 **16,384 输出、128,000 字节请求上限**，每项 **1,280,000 tokens**，连续 **5 次无进展、3 次拒绝**。本地输出上限以实际生效的 YaRN 配置为准。 [预算配置](../../configs/industrial/system_agents_20261120.yaml) · [本地配置](../../configs/industrial/qwen3_8b_yarn_40k_20261125.json)

**验收。** 用第 2、5、9 项的预检值构造预算边界，断言三组请求都能通过预留。再覆盖真实不足、单次超窗、精简后重新分词、请求未发出的退回、成功后的真实用量结算，以及远程专家仍按原方式预留。第 9 项的真实关单回归应在第一步直接完成，因此这里单独测试它的预算边界。

## 回归、冻结和后台运行

### 本地回归

每步先跑对应的边界和完整交接用例，三步完成后跑系统代理测试，以及涉及的运行时、专家上下文和评分测试。仓库已有批准、采样、检查交接、预算拒绝、来源回读及上下文精简的回归，用已有仿真夹具和可控模型响应验证流程。回归通过后再冻结。以下命令以现有运行环境为入口。

```bash
cd /opt/data/private/AssetOpsBench
app=/opt/data/private/industrial-persistent/env-system-agent/bin/python
"$app" -m pytest -q tests/industrial/system_agents tests/industrial/test_expert_context.py
git diff --check
```

### 冻结和启动

1. 为本轮选一个新的运行目录，用下面的入口仅准备冻结包。检查清单中的源哈希、任务和独立初始状态、实际模型配置、预算和评分版本。九项沿用 `normal_raw_state_v4_runtime_evidence`，与上轮可比。 [运行器](../../scripts/industrial/run_system_agents_20261120.py) · [九项执行协议](SYSTEM_NORMAL_RESTART_PLAN_20261120.md)
2. 根据新冻结包列出外部调用的专家角色、服务方、请求可能携带的内容及批次调用范围。按当前配置，若每项维持 120 次 API 调用和 128 万共享 tokens 的上限，九项对应最多 1,080 次 API 调用、11,520,000 个共享 tokens。用实际授权答复运行 `authorize --reply-file`，生成绑定本次清单的 `current_operation_grant.json`。
3. 以历史 `launch_tmux.sh` 为模板生成新包的启动脚本。保留本地模型服务启动、身份及窗口健康检查、执行、落盘和离线评分。核对脚本的输出目录、端口及 GPU，尤其是比较脚本所指的前一批路径应改为 `v4_stage_handoff_20261126/base_dev9`，比较脚本及其依赖应在新路径可用。实际启动使用 `/opt/data/private/tools/tmux/bin/tmux`。确认会话启动后交给后台执行，等九项结束再统一查看。普通质量失败记录后继续下一项，工程异常、效果未知或用量未知按冻结协议停止新增调用。 [历史启动模板](../../artifacts/industrial/system_agents_20261120/v4_stage_handoff_20261126/base_dev9/launch_tmux.sh)

```bash
cd /opt/data/private/AssetOpsBench
app=/opt/data/private/industrial-persistent/env-system-agent/bin/python
runner=scripts/industrial/run_system_agents_20261120.py
op="$PWD/artifacts/industrial/system_agents_20261120/v4_completion_workorder_budget/base_dev9"
"$app" "$runner" prepare --output "$op" --split dev --coordinator local --local-yarn \
  --scoring-version normal_raw_state_v4_runtime_evidence
```

生成新启动脚本且已拿到对应的授权答复文件后，沿用上面的 `app`、`runner`、`op` 变量。将示例中的答复文件路径替换为真实路径。

```bash
reply_file=/path/to/actual_user_reply.txt
tmux_bin=/opt/data/private/tools/tmux/bin/tmux
"$app" "$runner" authorize --output "$op" --reply-file "$reply_file" &&
"$tmux_bin" new-session -d -s aob-completion-dev9 -c "$PWD" \
  "bash '$op/launch_tmux.sh' '$op' >'$op/launch.log' 2>&1" &&
"$tmux_bin" has-session -t aob-completion-dev9
```

### 跑完后统一分析

同时核对 `summary.json` 和 `OPERATION_CLOSED.json`。确认记录覆盖 **9/9** 且未启动数为零后，报告程序通过数是否达到 **3/9**，并注明独立语义审阅状态。逐项核对第 1、8、9 项的终态、触发 `finish` 的主体及关单后模型调用次数，第 2、4、5、6 项工单实际推进的状态，以及专家输入 tokens、重复委派和发送前预算拒绝。根据真实业务所需请求的预算缺口再决定是否调整 **128 万** 上限。 [离线评分入口](../../scripts/industrial/evaluate_system_operation.py)

## 新对话启动语

> 请在 AssetOpsBench 仓库中读取 `docs/industrial/SYSTEM_COMPLETION_WORKORDER_BUDGET_HANDOFF_20261127.md`，按文档顺序实现自动收尾、专用工单入口、本地真实 token 预算预留。先完成本地闭环回归，再准备并核对新的九项冻结包。具备本批次授权后，用指定的 tmux 后台运行，等九项结束后统一分析。
