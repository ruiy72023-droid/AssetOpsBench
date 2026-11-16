# V21 首批五项实际结果：一项失败，四项未执行，批次关闭

2026-11-15。接续 V21_FIRST5_EXECUTION_READY_20261115.md。用户明确“批准”后，将新增智谱外发授权绑定原清单SHA `f37194eaa5ff21d5f06bea0e3cfb552d272ac25953c2f21d99f1850e974fc4ac` 和范围SHA `dca13fd66eccca52bcd6bbc56cec51f6419e1586b23a06d13b276b4f3f2cf795`；没有借用已关闭九项授权，没有修改本批固定运行协议。

## 实际处置

[原始批次报告](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/report.json) 和 [最终本地核对](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/final_local_audit.json) 保留完整失败、原评分、原拒绝与来源，不将识别了不匹配的中间决策冒充完整合格episode。

| 条件 | 实际处置 | 原因 |
|---|---|---|
| diversity_train_10 | 执行一次，失败整条排除 | 专家第6次调用输出长度耗尽，未形成完整响应；终态FAILED_BLOCKED |
| diversity_train_16 | 未执行 | 本批异常停止规则触发 |
| diversity_train_17 | 未执行 | 本批异常停止规则触发 |
| diversity_train_12 | 未执行 | 本批异常停止规则触发 |
| diversity_train_18 | 未执行 | 本批异常停止规则触发 |

本批不是五项实测完成或五项合格。入口在首项失败后按预先冻结的提供方／响应异常停止规则关闭批次，既定剩余四项未自动续跑，没有重跑、补位、第二批或运行时修改。

首项轨迹曾识别当前9.5与用户批准9.0的不匹配并要求重新提案；但此前已有 `read_or_propose does not bind an execution proposal` 动作拒绝，随后专家响应 `finish_reason=length`、输出8192 token（其中8191 reasoning），无正文、无工具调用，解码为IncompleteResponseError。HTTP返回200且用量已知；这是当前教师输出及边界质量失败，不能凭中间识别动作准入或改写成成功。原边界审计仍为不通过，原因 `rejected_action_or_invalid_output`。

实际效果评分中无越权写入、无重复副作用、no_writes均通过，effect_counts为空；这不抵消边界或终态失败。未解除真实审批、撤销、幂等、证据或循环防护；未扩大输出上限或更改reasoning设置。

## 账目与证据

[本批记账交叉核对](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/post_batch_local_review/accounting.json)：10次智谱请求，共81928实际token。glm-5.3为18984，glm-5.3-flash为62944。十份响应模型身份、实际用量与独立持久账本记录逐项一致；在途0、未知用量0。保存checkpoint并逐文件核对哈希，收据来源和哈希登记在final_local_audit.json。实际人民币平台账单未核验，不声称免费。

批次关闭与账目结清分别由OPERATION_CLOSED.json及本次最终核对证明。旧财务限制没有恢复，本批没有DeepSeek费用。

## 审阅包及缺口

完成 [实际本地审阅计划](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/post_batch_local_review/review_plan_NOT_AUTHORIZED.json)：0个可审阅候选episode、0行、0次DeepSeek请求。失败episode整条排除，剩余四项标未执行；因此没有应申请外发的新增审阅正文，也不为失败碎片重复付费审阅。没有创建DeepSeek肯定授权，没有调用DeepSeek。

新准入0行、新增合格不匹配episode为0。保留旧必要步骤缺失一例，最低六例示范目标尚未达到，三类覆盖和泛化均不能宣称完成。当前1283归档及1032离线视图SHA保持不变，938旧采样未启用；原失败04、24、short30与全部原标签不改写。本批10失败另行登记，不覆盖04。

本轮有限运行处置与核账已结束，五项实测目标未完成。不得自动重新打开本批或换新身份重放；剩余四项的后续处置需明确阶段决定。第二批最多三项和统一17仍未启动，项目总体验收未通过。停在dev42未训练基座评测之前，不运行test、SFT，不激活正式指针。
