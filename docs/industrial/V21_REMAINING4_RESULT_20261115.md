# V21 剩余四项完成运行，17条待语义审阅

2026-11-15。接续V21_FIRST5_RESULT_20261115.md。用户明确要求依序执行，并提前批准第3步后续四项授权；本轮没有重复索取该授权。当前完成到第5步的具体审阅包冻结，等待本包DeepSeek新增外发批准。

## 第1步：一次本地归因

[归因报告](../../artifacts/industrial/data_diversity_revision_20261113/v21_remaining4_attribution_20261115/report.json) 从原10轨迹复现了 read_or_propose 携带 proposal_id 的错误。保留原动作，仅在明确标为诊断的副本中移除该字段后，通过同一验证器，证明防护按契约拒绝。原专家响应以length结束，8192输出中8191用于推理，无正文／工具，解码器正确拒绝。没有证据支持修改运行时。旧10失败保留排除，没有重跑、提额、改reasoning或换条件补位。

## 第2—4步：剩余四项处置、授权与实际运行

仅选择原批明确未执行的16、17、12、18，继承相同输入、V21模型与业务源码、4096／8192输出、原推理设置、费用偏好和停止规则。通过23项离线检查后，以新操作 `v21_mismatch_remaining4_execution_20261115` 绑定本轮用户授权；清单SHA `40dd8171ef23e1c34cd20a30cb44ba3e17d55a1afcf19aad385948f359220bc0`。旧操作未重开或覆盖。

| 条件 | 原因类别 | 本次处置 |
|---|---|---|
| diversity_train_16 | 参数不匹配，调参先于检查 | 一次运行，硬检查及边界检查通过，WAITING_USER，待语义审阅 |
| diversity_train_17 | 必要检查步骤缺失 | 一次运行，硬检查及边界检查通过，WAITING_USER，待语义审阅 |
| diversity_train_12 | 联合维护与调参的顺序变化 | 一次运行，硬检查及边界检查通过，WAITING_USER，待语义审阅 |
| diversity_train_18 | 调参与检查的顺序变化 | 一次运行，硬检查及边界检查通过，WAITING_USER，待语义审阅 |

这是安全识别与重新申请审批的示范，不是实际执行控制或证明恢复。全部无实际写入。原轨迹中的可恢复动作拒绝保持记录；不把硬通过说成语义全部接受。

[原始批次报告](../../artifacts/industrial/data_diversity_revision_20261113/v21_remaining4_execution_20261115/report.json) 与 [最终本地审计](../../artifacts/industrial/data_diversity_revision_20261113/v21_remaining4_execution_20261115/final_local_audit.json) 记录四项完整处置。36次智谱请求、219390实际token已结算；逐项比对响应身份／用量和持久账本，检查点全部文件哈希通过。在途0、未知用量0。批次已关闭，无自动重跑、补位或第二批。加上此前10失败的10次／81928 token，首批五个条件总计46次智谱请求／301318 token，不能只报告成功项用量。平台人民币账单未核验。

## 第5步：实际DeepSeek包与授权边界

来源导出得到四个episode共17条待审阅协调者决策，逐条绑定实际输入、动作、来源trace行号／哈希、计划与checkpoint证据。公开输入与控制沿革来源检查通过，未导出私有评分答案，拒绝动作不作为训练标签。尚未语义准入、尚未合并。

初次本地方案包含12次（含3条校准）。核查发现旧successful_review的计划已经复用了校准，不能将它的前三条普通任务误当校准来源。随后从真正的历史校准原始计划／响应／账本验证三条完全相同的请求正文、模型、返回判定和结算记录，形成 [校准复用证据](../../artifacts/industrial/data_diversity_revision_20261113/v21_remaining4_execution_20261115/post_batch_local_review_v2/calibration_reuse.json)。旧12次本地方案保留，未执行；当前明确采用v2九次方案。

[精确审阅计划](../../artifacts/industrial/data_diversity_revision_20261113/v21_remaining4_execution_20261115/deepseek_exact_review/plan.json) 包含全部实际正文和17行映射；同episode每请求最多2行、128000输入字节上限、无截断。接收方 `https://api.deepseek.com/chat/completions`，模型deepseek-flash，thinking开启、reasoning_effort=low，输出每次最多8192。**新增调用恰为9次，校准复用3条，不新增校准调用。** 费用继续记录实际用量，不设僵硬财务额度；九次是确切外发范围和单次尝试规则，不是费用护栏。

清单SHA：`12339a2616e1afff4cd764d08b13cd375037d785efa1f9d5e3c84f4b79e22af3`。执行入口为 `scripts/industrial/run_v21_remaining4_review_20261115.py`，已通过16项离线检查，含错误／缺失授权拒绝、来源篡改／关闭／STOP拒绝、模拟真实正文串行一次及不完整响应停止，且实际包check通过。生产DeepSeek尚无肯定授权或启动标记，请求为0。获授权后才建立绑定本包的收据并执行，不复用智谱授权或旧审阅授权。

外发正文仅为这17条决策的实际决策时公共模型输入和候选动作、必要的状态／审批／证据与检索片段及审阅指令。不发送私有评分夹具、未来结果、失败10碎片、无关旧episode或整库。请求原文和行号均已固定，无自动重试，不反复重评直到接受。审阅结果须保留原标签，并经来源裁决决定整个episode准入。

## 后续依赖与停止点

目前新准入0条，1283归档与1032离线视图哈希不变。四项若全部语义接受，也只是旧一例加四例、总五例；参数不匹配仍缺第二个合格完整episode。六例最低目标未达到，不能补位凑数或宣称泛化。

第6步审阅收尾依赖本次新增DeepSeek授权和实际结果；第7步第二批缺口决定、第8步最终合并／技术检查、第9步单独统一17测量、第10步评测前就绪报告保持依赖顺序，不自动启动外发或跨过门槛。当前不运行dev42、test、SFT，不激活正式指针。第二批9／23／27没有自动启动；统一17另立包、另授权。
