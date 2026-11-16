# 2026-11-13 九步执行记录

本记录接续 RESUME_20261113.md。用户已授权继续九步；实际验收不通过时不激活正式训练，也不补写通过标记。

## 已完成的数据阶段（1—4）

最终数据位于 `artifacts/industrial/final_candidate_v2_20261113/`，1190 条、127 个 episode、9 个原训练组，重复移除 0。数据 SHA256 为 `d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac`。

- `evidence_index.jsonl` 为逐行原始输入/输出 trace 与历史迁移入口；原 1170 条重新通过原审计器的受限路径适配审计。原始数据、旧报告和旧哈希未改写。
- `source_evidence.resolve_trace` 通过哈希绑定的隔离恢复清单读取旧 trace，不恢复旧活动业务目录；篡改、路径逃逸和迁移测试通过。
- `evidence_registry.json` 登记历史恢复文件、逐项审阅、失败、迁移及审核工件；`coverage_compatibility.json` 登记动作契约、提示和仿真合同的显式差异。
- 保留 26 个原字节语义锚点和固定替代样本、30 个恢复样本、11 个控制绑定的历史审阅范围；原 75 条待审、12 条能力冲突继续排除；新 20 条来自 5 个成功 GLM episode，失败片段不入库。
- 方案不匹配、撤销后重新批准、待批准和有效批准均有真实可见状态示范；实际执行方案包含清洗、设定 8.5、设定 9.0。补充场景留在 v2_revision/train 家族，原 dev/test 各 42 项不动。
- `semantic_coverage_decision.json` 通过的是这份精确数据的有限范围整体决议，不声称逐条穷尽证明。`data_card.json` 已签发 `accepted_for_sft`；不等于正式训练入口已通过。
- 官方 Qwen3-4B tokenizer + Verl MultiTurnSFTDataset 全 1190 条审计通过：最大 prompt 43865、完整样本 43933、49152 上下文中预留输出 2048，无截断。仅动作、EOS 和官方模板尾随换行受监督。

## 统一协议和预算（5，进行中）

固定集合：原 train 9 组按固定种子各选 1 项，加边界 8 项，共 17 项。统一协调者输出 2048、专家输出 4096，原整任务 40 API/120000 tokens 等上限不临时按任务修改。

历代目录 `artifacts/industrial/common_budget_calibration*_20261113/` 均保留各自 source_bundle、选择、计划及结果。

- 第一代首项误将“供用户批准”判为专家批准：真实功能误报，1 次请求、无业务写入；修复且增加正反例。
- 第二代协调者把 proposal ID 填到 operation_id，系统正确拒绝；提示澄清三个意图均不使用 operation_id，未放宽校验。
- 第三代创建工单通过，草案任务访问已不存在的旧 failure_mode 数据库失败；改为按原 native loader 规则冻结的只读样例目录，绑定 SHA，仅含原 pump 记录，未补造 chiller 内容，也未恢复旧业务库。
- 第四代完整 17 项测量已结束，9 通过、8 未通过，不接受。2 项预算耗尽，3 项文本护栏误报，3 项模型工具/结果格式错误。失败 RUNNING 诊断均在费用结清后另存 FAILED_BLOCKED checkpoint，原 summary 和原评分不改写。
- “勿执行”和“执行后的验证步骤”护栏误报已修复，独立执行/审批指令仍被拒绝。多分支 propose_workorder 的根 schema 现在显式列出字段，原 oneOf 分支和全部 payload 约束原样保留；`current_tool_contract_delta_20261113/report.json` 记录逻辑等价证明。
- 第五代固定相同 17 项，统一 320000 整任务 tokens，其他角色/调用/步数上限不变；所有任务使用相同 native 有界模型错误恢复，不重试 Provider 请求，不按失败任务扩额。此轮与后续本地协调者评测采用相同恢复机制，全部拒绝仍记录。前两项创建、草案已通过；lost_receipt 已执行一次创建，但模型反复 finish 而不核验 unknown 操作，系统正确阻止完成并 FAILED_BLOCKED，属于模型路线失败，尚不接受整体校准。

## 4B 技术验收（6，进行中）

- 原 49K/21 步连续和新进程恢复证据已复核复用：`qwen3_4b_stability_reuse_v3_20261113/result.json`。两份模型缓存全部分片重哈希、关键配置一致、LoRA 和优化器 AST 等价、全部 loss/grad_norm 有限、step21 连续/恢复精确一致、1728 个优化器字段为有限 FP32。此证据适用于原 BF16 参数存储配置，不能自动迁移到后续可能修改的数值配置。
- `qwen3_4b_full_output_20261113/result.json`：实际 47104 输入 +2048 输出 =49152，峰值 allocated 18796449280 字节；原始强制输出诊断保留。精确 greedy 复验 `qwen3_4b_full_output_greedy_20261113/result.json` 已通过，峰值 18796448768 字节，不把容量输出当任务预测或训练标签。
- 实际 1190 行及 1189 行的加载、大小 1 尾批、新进程恢复，逐项 token/mask/索引精确一致。`artifacts/industrial/qwen3_4b_real_loader_20261113/persistent_backup.json` 已核验 9 个文件、13139072 字节。实际 SP2 优化器尾批恢复还需独立验证。
- 完整原始 4B 的原 BF16/SP1 与 BF16/SP2 两步对照 **未通过**预先阈值：相对梯度误差约 12.4%/25.4%，优化器差异超标。`qwen3_4b_distributed_parity_v2_20261113`、`v3` 的原计划和失败日志保留；不是小模型证据。
- 逐 token 观察确认输入、位置、掩码、标签相同。禁用 BF16 reduced-precision matmul reduction 后首步 loss 精确对齐，首步梯度相对误差降至 1.0%，但优化器及第二步仍超标。FP32 参数存储、eps=1e-4/1e-3 的两步自由演化对照也仍失败，全部保留，不放宽原阈值；这些备选参数未用于新的训练配置。
- 补充实验区分相同参数下的梯度与不同更新后训练轨迹：`qwen3_4b_frozen_gradient_20261113/result.json`，原 9 个训练组各首条加补充首条，共 10 条、5 批真实完整 4B 输入；LR=0 只用于固定参数，每批核对初始参数、输入、mask、位置、标签一致。原损失/梯度阈值保持 0.03/0.08/0.002/0.08，5 批全部通过，loss 差均 0，梯度相对误差 0.61%—1.16%。此项只证明梯度，不声明训练更新轨迹一致。
- `qwen3_4b_optimizer_reference_cuda_20261113/result.json` 将实际 4B/SP2 两步裁剪后的梯度送入 CUDA torch FP32 AdamW 参考，2 个 rank 的 master、moment 和 BF16 更新参数精确一致，原 eps=1e-8 不变。CPU 参考在 FP32 最大差 1.9e-9 时仍出现 BF16 中点舍入差，按预设“BF16 精确”规则判失败并保留；CUDA 参考使用相同设备算术。原自由演化失败并未改成通过，最终数值验收需明确说明二者的范围。
- 新候选 `verl_4b_formal_numeric_unaccepted_20261113.yaml` 只关闭 BF16 reduced-precision GEMM reduction 和 TF32，保留原 BF16 参数、FP32MasterAdamW 和 eps。原配置及哈希不改写。新 `/opt/industrial-training/qwen3_4b_numeric_stability_20261113/` 正在对最长的 42 条不同真实决策加无监督前缀做 49K/21 步，再由 checkpoint20 启动新进程运行 step21，尚未验收。前三步均有限，完整训练约 117 秒/步。

## 回归和正式入口（7—9 尚未激活）

`artifacts/industrial/current_protocol_regression_v2_20261113/report.json`：717 passed、5 skipped、176 个旧冻结 Judge 协议拒绝。176 个均为 protocol/source changed 或 protocol or packet changed；未发现未分类的新功能失败。第一版 714 passed 的记录也保留。保留 pytest 原退出失败和原日志，**不称全套绿色**。新记录绑定当前源码，旧 packet 及其 SHA 不重写，当前运行仍拒绝旧协议包。

最终 4B 数值/预算尚未通过，当前协议 base dev 尚未运行，test 保留。正式 experiment pointer 尚未创建，`require_formal_4b` 继续拒绝。未启动正式 SFT/GRPO/P14/P15，所有诊断 checkpoint 均不得用于初始化正式 SFT。

`run_4b_current_dev_20261113.py` 已准备固定原 dev42 的入口：必须先有接受的统一预算；验证本地原始 4B 或明确 LoRA 的 identity，不把低基座成功率作为拒绝条件；精确授权 GLM 专家、保存原始记录和费用。相同 driver 支持后续 adapter dev，且只有冻结方法选择 manifest 后才开放原 test42。此入口尚未执行，不能把代码准备当成基线结果。

## 17:22 接续状态

- 第五代 case04 为 HTTP200 且 usage 已完整结算的 4096-token 专家输出：工具参数被截断而 JSON 无法解码，实际 16232 tokens 保留。并非账户余额不足。原失败和冻结源码保留；严格核验原始响应、精确身份、cap、receipt 和已知 usage 后，按既有 reconciliation 流程解除对应 halt。没有删除 reservation、未知费用保留项或用量；全局 `paid_api_enabled=false` 不变。
- 第六代仍为相同固定 17 项，统一协调者 2048、专家 8192、整任务 320000 tokens，native 有界模型错误恢复，未针对单个失败任务扩额。`common_budget_calibration_v6_20261113/` 正在执行。前 3 项通过，case04 为 HANDOFF_PENDING，当前整体尚未接受。
- 最新当前协议回归 `current_protocol_regression_v3_20261113/report.json` 为 721 passed、176 个历史协议 SHA 拒绝、5 skipped；176 个旧失败原样保留。新回归绑定最新 src，未分类功能失败为 0。
- LoRA 导出诊断 `qwen3_4b_lora_export_diagnostic_v2_20261113/export_report.json` 已通过：真实 4B/SP2 的 144 个 LoRA 张量经官方分片合并与 PEFT CPU 架构加载逐值一致；rank8/alpha16/q-v，绑定实际源配置。首次 meta 加载失败完整保留；没有将任何诊断 adapter 用作基座或正式 SFT 初始化。
- 新 49K/21 步已完成 16 步，尚未取得最终连续/恢复结论。`continue_4b_numeric_acceptance_20261113.py` 已启动等待流程：仅在该报告通过后，依次运行实际 4B 数值候选尾批恢复、导出本次 long checkpoint21、实际 LoRA 47104+2048 输出、完整 native checkpoint 的持久复制和逐文件读回。子阶段失败即停止，不自动重试，不激活正式训练。
- 正式激活脚本 `freeze_4b_formal_experiment_20261113.py` 已准备，实际 dry run `formal_4b_readiness_v1_20261113/readiness.json` 返回 `blocked_pending_evidence`；缺 49K 新数值最终恢复、实际尾批、实际 LoRA 全输出、预算接受和原 dev42 基线。只在上述证据全部有效且真正 `require_formal_4b(candidate_pointer)` 通过后才允许发布正式 pointer；当前 pointer 仍不存在。
- 基线 driver 在首次执行前补齐 Provider failure 的显式捕获，避免 Runtime 将供应商异常转成终态后继续请求；原始 API、本地推理日志和 expert_contexts 均保存。4B 服务加载 adapter 时显式保持 BF16，避免 PEFT 默认升为 FP32，使容量验收与后续基座/adapter 推理 dtype 一致。基线尚未启动，协议还未冻结为正式评测版本。

## 17:34 增量：49K 通过与下一版协议修复

- `/opt/industrial-training/qwen3_4b_numeric_stability_20261113/result.json` 已实际通过。42 条不同最终真实决策、每条补无监督前缀至 49152，21 步损失和梯度全部有限；step21 loss=4.187321662902832、grad_norm=26.75，连续和新进程恢复完全一致。两 rank 各 144 个 adapter 分片张量、432 个 FP32 优化器字段逐值一致；原始 checkpoint 序列化 SHA 不同，并未声称文件字节相同。当前通过报告在本地，完整持久复制仍待流水线完成。
- `qwen3_4b_numeric_acceptance_pipeline_20261113/events.jsonl` 已接续实际 4B/SP2 的 [2,1] 尾批训练/恢复，后续实际 LoRA 全输出和完整 checkpoint 备份按计划串行执行，失败停。
- V6 case04 未建工单，虽完成控制并正确待交接，严格评分仍失败；case07 恢复任务在请求前触发输入 cap，重建请求为 69600 字节，超过 64000；没有发出被拦截的请求。记录见 `case_07/input_limit_failure_analysis.json`。case08 同样触发输入 cap，并出现“等待用户批准”被当作专家申请批准的真实护栏误报；原 trace 保留。
- 输入 96000 字节统一候选采用新版本 `run_glm_boundary_budget_pilot_v2_20261113.py`，原 64KB runner 不改；`controlled_teacher_calibration_v5_20261113.yaml` 保持协调者 2048/专家 8192、整任务 320K/40API、共享批次 8M 等其他限制。仅精确新 scope 控制副本使用新 cap，全局 paid=false 和原控制文件不变。
- 已准备但未发请求的 V7 取消，`common_budget_calibration_v7_20261113/cancellation.json` 明确 0 请求；不能把该轮计作实验。原因是刚复现护栏误报，应先修复后重新冻结。隔离加载候选源码的专项测试 24 passed；原源码尚保持 V6 冻结版本。修复前实际失败 2 项的日志也保留。
- `repair_and_recalibrate_after_v6_20261113.py` 已启动：等待 V6 固定 17 项结束，按 SHA 核对原文件后才应用“等待/等候/待外部用户或协调者批准”的精确修复，跑完整回归并登记 v4；只有不存在未处理的供应商/输出/财务故障时，才为相同 17 项准备并执行统一 96KB 的 V8。独立批准、请求用户批准和执行指令的反例仍必须拒绝。不改运行中的冻结源码，不给某个失败任务临时扩额。
- 正式训练后备份和 dev 检查点选择脚本已准备。选择规则保持原规划：成功数最大、非法提议最少、Token 最少、较早 checkpoint；额外记录 dispatch rejections，但不新增选择优先级。正式配置/训练/test 仍未激活。

## 18:08 增量：步骤 6 完成，正式入口只余预算和基线

- `qwen3_4b_numeric_stability_20261113/persistent_backup.json` 已逐文件读回核验 77 文件、24395046945 字节，包含完整 native model/optimizer/extra/loader/tokenizer 检查点；`qwen3_4b_numeric_tail_20261113/persistent_backup.json` 同样核验 83 文件、24524174561 字节。均是诊断证据，不能初始化正式 SFT。
- `qwen3_4b_adapter_full_output_20261113/result.json` 实际 4B+LoRA rank8/alpha16/q-v 完成 47104 输入+2048 输出，峰值 allocated 18802347008 字节；强制忽略 EOS 仅用于容量，不作任务得分。导出的 144 个 LoRA 张量与 native 分片、PEFT 加载逐值相同。
- `qwen3_4b_numeric_acceptance_pipeline_20261113/result.json` 为 `passed_all_technical_continuations`。结合原实际 4B 固定参数梯度、CUDA 优化器参考和官方真实加载器证据，最终数值候选技术验收已齐。旧 SP1/SP2 自由演化阈值失败仍是失败，不重标。
- V6 已完整测量 17 项：13 项严格任务成功，4 项失败（漏建工单、恢复输入 69600>64000、修订任务的等待批准误报及输入超限、未知操作反复查询触发 NoProgress）。8 个审批边界全部通过。原报告 `not_accepted`、原评分和源码 bundle 保留。
- V6 结束后才应用等待外部批准的护栏修复；当前 `current_protocol_regression_v4_20261113/report.json` 728 passed、176 历史冻结协议拒绝、5 skipped，未分类功能失败为 0；完整 pytest 仍非绿色，原 packet/SHA 未重写。
- V8 已执行相同 17 项，统一协调者 2048/专家 8192/单请求 96000 字节/整任务 320000 tokens/40 API，无单项扩额、无 HTTP 重试。当前前 3 项通过，整轮尚未验收。V7 为未发请求的准备稿，已取消，不计实验。
- `budget_capacity_scope_20261113/plan.json` 在 V8 prepare 和首请求前登记独立容量判据：全部 17 项测量、无截断/cap 到顶/输入或资源预算溢出/供应商与基础设施故障/未知费用/未授权或重复副作用；完整恢复并关闭工单的任务和全部 8 个审批边界必须严格成功。其他模型质量失败保留原评分和资源余量。V8 的原 `budget_report.json` 继续按全 17 项严格任务质量判定，独立 `capacity_report.json` 明确仅接受预算容量和完整工作流示范，不把失败任务改成成功；不能仅凭资源计数正常就签发通过。
- `retrieval_inputs_4b_20261113/inputs.json` 登记 RAG worker/profile/corpus、两份原始检索模型与 tokenizer 的 27 个文件 SHA。基线/SFT 共用 driver 在 prepare/execute 检查这些文件，强制使用冻结的 RAG profile，并保存实际启动 metadata；检索行为本身没有改变。未安装的 SentenceTransformers 可选模块不用于本项目显式 pooling/yes-no 评分，不下载或伪造。
- `formal_4b_readiness_v2_20261113/readiness.json` 实际复查只有 `whole_task_budget`、`current_protocol_base_dev` 未通过，其他数据和技术项通过。正式 pointer 尚不存在。
- 当前自动接续入口是 `qwen3_4b_formal_continuation_v4_20261113/plan.json` 和 `events.jsonl`。它等待 V8 容量报告与完整技术报告，通过后才执行原 dev42 基座、不设基座成功率门槛；真正 `require_formal_4b` 通过后才激活正式配置，从原始 4B 训练 2 epochs，完整备份 checkpoint595/1190，固定 dev 规则选择后才开放选定 SFT 的 test42。任一故障保存证据并停止，无自动追加费用上限。前三版等待脚本均在 0 请求时因完善冻结范围而取消，原计划和源代码副本保留。
- 上述接续不自动运行未验收的 4B GRPO 或冒称 P14/P15 完成；这些仍是 SFT 方法固定之后的后续工作。全部费用 reservation/旧 unknown 保留、原全局 paid=false 不变。


## 4096 统一输出预留：V8 失败保留，V9 已启动

- V8 首 3 项严格任务成功，第 4 项协调者在 2048 上限内消耗 2047 个推理 token，未产生动作，HTTP200/finish_reason=length。整轮仅测到 4/17，严格任务报告及独立容量报告均 `not_accepted`。接续 v4 因预算门禁停止，基座、正式训练均未执行。
- 已严格核验该已知上限响应的请求身份、原响应、usage 与收据，8090 实际 tokens 仍保留；新增 2048 协调者空响应核验规则及正反例 30 passed。原 reservation/unknown/旧 halt 均不删除，全局 paid=false 不变。
- `current_protocol_regression_v5_20261113/report.json`：733 passed、176 个历史协议哈希拒绝、5 skipped；未分类功能失败 0，完整 pytest 仍非绿色。原冻结 Judge packet 与旧 SHA 原样保留。
- 新统一候选 `controlled_teacher_calibration_v6_20261113.yaml` 为协调者 4096、专家 8192、单请求 96000 字节、整任务 320K/40API；相同 17 项、相同有界恢复、无逐任务扩额。容量判据 `budget_capacity_scope_v2_20261113/plan.json` 在 V9 prepare 和首请求前登记，与 V8 的必要工作流/审批要求相同；旧判据及严格质量评分不改写。`common_budget_calibration_v9_20261113/` 已启动，case01 创建工单成功，尚未整体验收。
- 精确 1190 行和原 SHA 不变。`final_candidate_4096_audit_20261113/official_verl_audit.json` 已完成官方 tokenizer/Verl 全量审计：output_reserve=4096，最大 prompt43865、样本43933，监督掩码/EOS/官方换行一致，无截断，无新增划分。
- 4096 输出 profile 的训练上下文仍49152，模型/RoPE 覆盖及正式数值候选配置逐项相同，因此复用已通过的实际 4B/49K/21步、梯度、优化器、真实加载及实际尾批恢复证据。没有把其他模型或旧数值配置结果替代最终配置。
- 原始 4B 新完整容量证明已经通过：45056输入+4096输出=49152，225.285秒；忽略EOS仅作容量。实际 LoRA 同等预留复验仍在运行，只有两者通过并校验 unchanged-training-math 后才生成 `data_card_reserve4096.json`，保留原2048数据卡及证据。
- 正式入口构建器、基座/SFT评测 driver 现在绑定显式 profile/SHA/输出预留，拒绝与统一角色预算不匹配；原始与训练模型 descriptor 相同，仅模型身份单独记录。补齐正式 manifest 的相对路径冻结键，以满足现有真实 require_formal_4b 检查，不改门禁源码或放松要求。
- 当前接续为 `qwen3_4b_formal_continuation_v5_20261113/plan.json`。等待 V9 容量通过及新4096技术报告，之后按原计划执行 base dev42、实际正式入口检查、原始4B SFT、全checkpoint备份、dev选择及方法冻结后的test。尚未获得的结果不计为完成；失败即停，原8M批次预算上限不增加。


## 18:39 增量：技术证明齐备，修复 V9 新误报后启动 V10

- 实际4B+LoRA完整4096输出通过：45056+4096=49152，266.693秒，低于冻结300秒模型超时。原始基座225.285秒。`qwen3_4b_reserve4096_acceptance_20261113/result.json` 为 `passed_reserve4096_with_unchanged_training_math`，绑定旧训练数值证据、新格式报告和新profile；`final_candidate_v2_20261113/data_card_reserve4096.json` 已签发，原数据卡未覆盖。
- V9 case01创建工单成功；case02实际指令“禁止任何写入或执行”以及“禁止执行、写入、启停或申请执行批准”仍触发原精确短语护栏误报。明确归为真实功能问题，不能当模型质量失败绕过验收。原误报、任务评分与所有原API响应保留。
- 已停止 V9：在短暂暂停自有执行进程后核查账本无 reserved/settling，才发送中断；原响应、usage、收据均已结算。case03在本地checkpoint复制时中断，原部分副本保留，另存完整 `operator_stop_checkpoint` 和 `operator_stop_raw.json`，真实终态及停止时评分记录于 `interruption_report.json`；没有把它补记为原严格脚本完成。全局paid=false、旧unknown和所有reservation未删除。
- `coordinated_negation_guard_repair_20261113/` 保存原源码、候选、patch、修复前4项实际失败与修复后33项通过。修复仅识别有子句边界的明确禁止动作列表，独立的执行、批准和请求用户批准继续拒绝；intent/schema/工具allowlist/精确审批绑定均不变。
- 新版v3 pilot/common runner支持 `STOP_REQUESTED.json`，在下一次API预留之前安全停止。两项隔离测试证明停止时不会访问凭据、创建预留或发请求，无停止标记则仍走原预留边界；测试没有调用API。旧runner/source_bundle原样保留。
- 当前完整回归 `current_protocol_regression_v6_20261113/report.json`：742 passed、176历史协议拒绝、5 skipped，未处理功能失败0；不称全套绿色。真实正式入口预检 `formal_4b_readiness_reserve4096_v3_20261113/readiness.json` 应只缺统一预算和当前基座证据；正式pointer仍未创建。
- V10使用与V9完全相同的4096/8192/96KB/320K/40API参数和17个固定场景，修复后重新冻结运行。`budget_capacity_scope_v3_20261113/plan.json` 在prepare前登记，保留相同必要完整恢复和8审批边界判据，并绑定V6/V8/V9失败及修复证据SHA。`common_budget_calibration_v10_20261113/` 已启动，整轮尚未接受。
- 当前等待接续为 `qwen3_4b_formal_continuation_v6_20261113/plan.json` 和 `events.jsonl`。前一v5等待实例在0基座请求时取消，并复制所有原冻结脚本；原计划不改写。后续仍为预算通过→原dev42基座→实际正式入口→原始4B SFT→全checkpoint持久核验→dev选择→方法冻结后选定SFT的test42；任一门禁或费用上限失败即停。
- 接续排查先读取当前V10日志与v6事件，**不要重复启动已存在run或回放历史任务**。这不是SFT已完成或全部九步已通过的声明。


### 当前运行入口更新（v7，仅完善证据冻结；V10 校准未重启）

`formal_4b_readiness_reserve4096_v3_20261113/readiness.json` 已实际确认仅缺 `whole_task_budget`、`current_protocol_base_dev`。为把校准/基座的原始API响应、状态、检查点和身份记录全部纳入正式SHA清单，等待实例v6在0基座请求时取消并保留原脚本副本；当前是 `qwen3_4b_formal_continuation_v7_20261113`，V10仍为原同一运行，没有重启或回放。构建器将在验收完成后生成 `raw_acceptance_evidence_inventory.json`；原始诊断模型checkpoint继续由完整读回清单绑定。

集中状态快照：`artifacts/industrial/execution_checkpoint_v7_20261113.json`。活动日志 `/tmp/assetops_common_budget_v10_20261113.log`、`/tmp/assetops_budget_capacity_v10_20261113.log`、`/tmp/assetops_4b_formal_continuation_v7_20261113.log`；正式后续事件以 v7 的 `events.jsonl` 为准。当前V10 case01已成功，其他任务等待真实结果，不预报整轮通过。


## V10 已停止与 DeepSeek 新授权

V10 前三项创建/草案/丢回执任务通过。第4项协调者HTTP200输出4096，其中4095为推理且正文为空，finish_reason=length；13712实际Token已结算、未知0/在途0，原provider失败、FAILED_BLOCKED检查点及全部响应保留。整轮严格报告与容量报告均not_accepted（4/17），接续v7已经failed_closed，没有启动原dev42、正式入口或SFT。下一步仍需修复并验收统一协议，不能将1190条数据验收等同训练入口已通过。

用户随后授权需要时充分使用DeepSeek、不要限制额度过死。按 [DEEPSEEK_USAGE_POLICY_20261113.md](DEEPSEEK_USAGE_POLICY_20261113.md) 将同一DeepSeek额度10元扩为50元、续期30天，77条旧现金记录/1634份旧收据/旧halt均保留。原全局普通API开关仍暂停，具体新批次可在当前用户授权下准备，不逐笔请求许可；未自动回放任何旧任务。本次0新增API请求、24项现金预算专项通过。源码增加可选授权续期参数，旧冻结记录原样保留，当前源码的完整回归另登记v7。


DeepSeek预算更新收尾：27项相关专项通过；当前完整回归v8为748 passed、176历史协议SHA拒绝、5 skipped，未处理功能失败0，仍非全套绿色。首轮v7额外两项失败来自历史联通mock读取活动预算文件，已在测试中改用原SHA精确匹配的历史副本，新增篡改仍拒绝反例；生产runner与旧授权未修改，原失败报告保留。原生额度链在真实账本的内存副本验证通过，真实账本未新增API记录。最终证据 `deepseek_budget_renewal_20261113/verification.json`。


## 本轮接续增量：V10精确对账与V12真实校准（2026-11-13）

- 已读三份指定记录并核对实际进程；原V10/v7均未在运行，没有重启或回放旧任务。1190行训练数据SHA仍为d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac。4096技术接受报告绑定的5份数据/实际4B证据重哈希匹配，见 `protocol_revision_v11_20261113/technical_applicability.json`。
- 官方文档 https://docs.bigmodel.cn/cn/guide/capabilities/thinking 确认5.3不支持禁用思考，支持low。V10 case04 max思考耗尽4096共享输出。新版pilot_v4仅将所有协调者请求统一固定low；专家max、本地4B非思考、49152上下文、4096/8192输出、96KB输入、320K/40API均不变。训练数学/模型/数据/划分不变，不重复不相关容量实验。决议见 `protocol_revision_v11_20261113/decision.json`。
- V11预检因历史halt失败，0请求，原报告保留。`boundary_output_halt.py`增加4096协调者空length的精确已结算证据支持；新增真实V10正例及未知usage/错误总数/未达cap/非空正文反例，24项测试通过。按既有对账入口保留13712实际Token、所有reservation及历史halt，原paid开关仍false。精确收据在V10 case04 `output_cap_reconciliation.json`，没有删除旧证据。
- V12重新预登记相同容量判据/严格评分及17固定任务，新目录 `common_budget_calibration_v12_20261113/`。已实际启动：case01严格成功，5个协调者真实请求全部low且4096。整轮尚未验收，case02后仍待真实结果；不能将首项通过当整轮通过。
- 修改后完整回归实际753 passed、176历史冻结协议拒绝、5 skipped，原pytest退出1；不称全绿。原日志/XML在 `protocol_revision_v11_20261113/regression_after_reconciliation.*`，自动后续将在整轮完成后登记当前源码回归v9。
- 新观察入口 `scripts/industrial/watch_v12_and_continue_20261113.py` 已实际启动，只观察新V12、不回放。事件 `v12_execution_followthrough_20261113/events.jsonl`。容量通过后使用新 `continue_4b_formal_pipeline_v8_20261113.py`，依次原dev42→实际正式入口→原始4B SFT→持久备份→dev选择→方法冻结后选定test。任一门禁失败即停。原dev42/SFT/test目前尚未执行，正式pointer尚未激活；新接续准备不等于阶段完成。
- V12活动日志 `/tmp/assetops_common_budget_v12_20261113.log`。恢复先检查该目录case summary/原始响应、上述events及真实进程；不要再次执行已经started的suite、case或观察脚本。后续以最新真实报告为准。


## 数据优先：显式仿真机制扩展

用户要求优先补独立场景，暂不推进正式训练。已完成六种 opt-in 恢复机制、30 项真实流程可达性检查与117项针对性回归；新数据尚未验收。反复核验仅生成未激活采样候选。详见 DATA_DIVERSITY_20261113.md 和 artifacts/industrial/data_diversity_revision_20261113/simulation_extension_acceptance_v1.json。旧1190/dev42/test42保留；新教师试采使用统一候选参数和新冻结源码，不沿用旧协议的验收结论。


## 2026-11-14 数据优先接续

请求041bcdbbb084445aa7c60438e3d9ac97已按平台未计费确认对账。真实数据试采v2两例通过、一例完整恢复任务预算预留失败；保留9条待审阅候选。已修复opt-in公开完工合同矛盾，118测试及30场景重新通过。新统一参数四场景teacher_pilot_v3_20261114正在后台运行，详情及PID/SHA见artifacts/industrial/data_diversity_revision_20261113/continuation_20261114.json。正式协议、原dev42基座与SFT继续等待数据验收，不将试采当成正式验收。
