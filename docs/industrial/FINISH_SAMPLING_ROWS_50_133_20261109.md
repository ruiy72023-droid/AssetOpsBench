# 行66复用，行50理由超长止损（2026-11-09）

按用户要求复用行66同契约结果，并安排行50、133两次串行有限审阅。经核对三条代表校准的原始请求/响应/结算SHA、模型路由、SDK、Key文件修订、预算及v3协议，行66 request_id `06cbeb09-9df4-41cb-93d5-c385543c4092`可作为原有证据复用，无需重发。

实际只发送行50一条；完整返回后触发schema校验失败，按首错停止，行133未发送，授权已terminal。

| 行50字段 | 实际值 |
| --- | --- |
| 请求/响应model | deepseek-flash / deepseek-flash |
| HTTP / finish_reason | 200 / stop |
| 输入 / 输出 / 合计 | 18861 / 2483 / 21344 Token，输出含推理2164 |
| 原始模型判定 | acceptable |
| 严格v3结果 | ValidationError，未通过 |
| 直接原因 | reason为414字符，超过schema maxLength=400字符 |
| request id | fa537a29-6713-44de-9939-8683ba736493 |
| 行133 | 未发送 |

原始JSON/HTTP字节、SDK读取证据、usage及结算完整保存。SDK与原始外层model标签一致、raw SHA/独立JSON核对通过。模型判定的理由与引用完整可查，但不能把一个不符合当前严格schema的结果自动记为v3通过。输出2483小于8192，未发生输出截断；理由字符限制与总输出Token上限是不同约束。

## 离线诊断

保持完整原文不变，临时用诊断占位文本核对其余字段，task/version、必要条件、可见性与引用等均通过。单独的离线审计器以800字符作为候选上限校验原始完整reason，再对其余规则做同样检查，结果为`extended_shape_and_other_checks_valid=true`。这只说明一个候选边界可覆盖本次格式问题；它没有修改v3、没有修改原文、没有接受行50，也不把此次原结算失败改写成成功。新审计器src/industrial_agent/judge_reason_length_audit.py不接入生产调用；14项相关离线测试通过。800是本地候选值，不是模型能力或最佳长度的实证结论。

如果将来调整正式reason约束，应先版本化共同审阅协议、核对已有结果和适用范围，再按新协议验证；不能静默把旧v3的失败改成成功或混入旧共同6/27。行133已准备但由于首错停止仍未发送。

## 费用、闸门与证据

本次usage完整、缓存命中128输入Token；依既有项目高峰/缓存价格计算费用上界0.057336元，平台实际扣费未独立核实。原累计0.538180变为0.595516元，原5元额度剩4.404484元（按本地已结算/预留计算）。现代账本23次、194661累计单位，无未知现金、无在途；原22条账目、原收据、控制文件及原始/候选数据SHA保持。原cash halt继续保留，本次settled receipt额外记录`ValidationError`；ordinary paid=false，总输出验收名单空。

调用前专项27 passed、全量453 passed/4 skipped（65.79s）。新增离线理由长度审计专项14 passed。执行源与实际授权/原始响应见artifacts/industrial/finish_samples_20261109；`receipt_verified_summary.json`、`local_failure_diagnosis.json`、`proposed_reason_bound_audit.json`记录不同层次的结果。候选数据仍未accepted，未触发训练；Qwen3-1.7B主线不变。
