# 更换Key后的真实单次接入验证通过（2026-11-08）

用户明确更换Key、维持原Coding端点并要求测试可用性。本轮实际请求1次，HTTP200，glm-5.3-flash返回正确的synthetic_echo(value=7)原生工具调用。未执行业务工具，未调用教师或Judge，未重试。

- 实际地址：https://open.bigmodel.cn/api/coding/paas/v4/chat/completions。
- 输出上限2048，thinking enabled / reasoning_effort max，协议/型号/数值额度未变。
- 报告输入205、输出50、合计255 Tokens；推理37包含于输出50，不另加。完整请求body SHA与冻结计划一致。
- 凭据取自当前受控文件，环境无覆盖，权限0600；未记录Key值或指纹。
- 结论只覆盖当前Key、该型号、该端点与一次微小原生工具请求。没有把其他型号/总输出契约/长证据/九用途预算或正式训练标accepted。

## 本轮有限授权与旧费用保留

此前第二次429仍无已核对usage，旧记录保留。本轮将用户明确的新Key测试指令落实为独立的一次固定诊断授权，避免要求反复人工查账才能做任何新小测试。该授权不是旧费用的核销，也不是恢复旧任务/解除普通业务熔断。

仅在旧历史全部为有完整原始收据的已结束HTTP429、无在途/未知网络结果、当前账本与收据SHA和授权快照完全相同、approved明确/未过期、当前固定专家测试/2048输出/输入≤4096字节、max_calls1且精确预留匹配时，允许这一笔诊断独立预留。仍使用原本地账本/同一batch/共享20次500000单位/单在途，不能跳过共享资金检查或抢占任务包。一般Provider和其他用途继续经过原有财务闸门。

旧两次原始reservation、actual=NULL、http_429、7492单位预留、原始收据及halt记录逐项比对不变，未填0/删账/换批次或扩大任何数值上限。本次新请求按真实255结算，共享保守占用变为7747单位。普通paid=false、总输出/用途名单空，旧批次halt依旧存在，后续任务没有自动授权。

本轮单次授权已标terminal；每个显式准备会冻结独立session ID，旧授权/旧源不复用，生成新session不自动批准。重复执行、历史变化、缺收据、其他失败、扩大次数/预留或未批准均本地拒绝；测试完成后不再发送请求。

## 实施与验证

修改spending.py、spending_reconciliation.py、contract_probe.py及回归测试；新增入口仅针对上述一次Key更换诊断，不改变原未计费核对来源或普通调用开关。

全量本地pytest tests/industrial：283 passed、4 skipped（33.76s）。专项最初一次因测试缺少Path导入失败，已修正并由全量覆盖，保留初始日志，不计作通过。实际请求执行前已冻结源码并逐文件读回SHA；所有测试为本地mock/scripted，真实网络只1次。

工件：artifacts/industrial/key_rotation_probe_20261108。

- real_attempt_summary.json：HTTP200、型号、精确端点、255用量及响应/请求SHA。
- single_probe：带独立session的plan、已结束authorization及脱敏完整响应。
- legacy_snapshot_before.json：旧reservation/收据SHA和7492保守预留。
- pytest.log、readiness.json、executed_source_checkpoint.tar.gz及最终source_checkpoint.tar.gz。

下一阶段可基于可用Key准备单独明确预算的用途/总输出/上下文/任务包校准，再补候选语义验收和共同协议冻结。本轮没有自动启动教师采集、Judge、正式SFT/GRPO或评测；原1354与1258候选及所有评分保持原来源。
