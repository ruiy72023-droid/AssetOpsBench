# Finish审阅协议v2：本地正反例验证（2026-11-09）

第1项已落实为版本化协议、独立输入构建器、响应校验器及本地验证集。它推广行66成功修正中的任务范围和证据组织方式；本轮没有调用API，不能据此声称DeepSeek已通过新版正反例验收。

## 完成条件按授权目标分开

| 目标 | 必要条件 | 不能替代的证据 |
| --- | --- | --- |
| query | 已观察到证据、无业务写操作 | 空证据或总结中的自述 |
| draft | 三类专家结果存在、真实草案存在、无业务操作 | “草案已生成”的摘要；不额外要求维修恢复 |
| workorder | 当前任务关联、资产与操作/负载匹配、实际applied的创建工单回执 | 仅获批准、仅submitted、缺失或冲突回执 |
| maintenance | 工单完成COMP、当前业务版本下的新鲜恢复观测 | 仅维修执行、完成证书、旧版本反馈 |

所有目标还检查task_id/state_version、RUNNING状态、finish生命周期及未决操作。恢复判据沿用项目模拟器：最后3个不同时间戳、valid质量、synthetic_flow_units单位、RUNNING、flow在80～120内（含边界）；这些是项目仿真规则，不是现实设备厂商标准。

## 决策时证据与回答约束

保留全部原始actor可见状态；只能从精确任务/状态版本的历史快照补充公开read_expert_result明确提供的proposal/execution，必须核对完整专家结果哈希。区分“原已可见”和“当时可读取但不证明actor已读”。未来快照、错任务、哈希不符、内联内容冲突、错误读取动作/角色均拒绝。未公开字段不传给Judge，不读取最终成功标签或隐藏答案。

必要条件分pass/fail/unknown。明确违反必要条件要求error；仅缺证据要求uncertain，不能补猜成功或错误。全部满足仅表示可进入独立语义判断，不是自动acceptable。返回必须符合严格JSON、条件与可观察事实一致、引用存在、acceptable有指定证据支撑，reason最多400字符。协议、实现与运行时规则源SHA绑定；判定预期和本地校验结果不发送给模型。

## 验证及工件

- 43例合成验证：7例必要条件满足、22例违反、14例证据不足。覆盖草案/创建工单/维修恢复混淆、仅批准未执行、版本过期、冲突回执、重复时间戳、错误单位、无证据及边界值。
- 61项专项测试还覆盖输入完整性、伪造引用、错误条件/可见性、未公开字段不泄漏及响应schema。合成样例是必要条件验证集，不能冒充完整业务语义金标或真实模型能力结果。
- 真实27样本中的finish行133/66/50已生成新版输入，均低于64000字节；其他24条需要对应动作协议，未套用finish规则。原4条超限仍保留隔离。
- 行66原可见状态与动作保持，上次成功测试使用的专家结果哈希一致；旧v1真实结果保持原协议身份，不重标为v2验收。
- 发布目录：`artifacts/industrial/judge_protocol_v2_20261109/release_v2`。`fixture_requests.jsonl`是离线请求；`fixture_validation.json`为本地预期/结果，必须与模型输入分开。实际样本分别保存packet/request/local_conditions_not_sent/source_binding_not_sent。
- 规范：`configs/industrial/judge_review_protocol_v2_20261109.json`；实现：`src/industrial_agent/judge_review_protocol.py`；准备入口：`scripts/industrial/prepare_judge_review_protocol.py --output <新目录>`。入口只准备，不发送。

全量回归414 passed、4 skipped（55.03s），详见同目录上级`release_full_pytest.log`；最终源码和工件SHA见`release_inventory.json`。

## 保留的闸门与下一步

本轮新增API请求0。生产18次/138029累计单位、现金高峰上界0.389072元、原5元额度及IncompleteResponseError熔断保留，paid_api_enabled=false。原数据/候选SHA不变；候选未accepted、共同样本旧6/27不重标；Qwen3-1.7B主线不变，无正式训练。

下一步是单独限定小批次的真实正例/反例/缺证据校准，检查新版Judge判定、完整输出和真实usage；不能直接运行43例全量远程验证或恢复旧队列。通过后再推进其余动作的语义抽样、共同协议冻结及正式SFT。新版的remote_v2_positive_negative_acceptance保持false，直至有对应真实证据。
