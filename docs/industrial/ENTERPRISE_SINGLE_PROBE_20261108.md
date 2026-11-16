# 企业端点单次验证：HTTP429 / 1113（2026-11-08）

用户要求继续先前说明的最多1次专家验证，并明确回复旧请求“平台明确说明未计费”。本轮据此完成有依据的财务核对并实际发送1个新端点请求，无其他调用。

## 实际结果

- 模型：glm-5.3-flash。
- 地址：https://open.bigmodel.cn/api/coding/paas/v4/chat/completions。
- 请求：固定synthetic_echo(value=7)，max_tokens2048，thinking enabled / reasoning_effort max，非流式、auto工具；不执行业务工具。
- 返回：HTTP429，业务错误码1113。根据[官方错误表](https://docs.bigmodel.cn/cn/api/api-code)，平台以“账户已欠费”拒绝请求。不能仅凭此判断套餐余量、企业项目归属或超额付费设置的具体问题；也不能推断旧标准端点那次缺失业务码的429一定相同。
- 新reservation：0b7ae8fd9f344ed19a506d76ecf46561。usage未报告为可核对值，actual=NULL，保留3746预留；未假定未计费。仅旧请求获得用户转述的未计费确认，不能套用于本次新请求。
- 本轮1次网络请求、0重试、0教师、0Judge，已立即停止。单次授权标terminal，批次再次熔断，普通paid=false。没有总输出/用途/任务包accepted或training_acceptance。
- 凭据来自受控Key文件，环境ZHIPU_API_KEY没有覆盖；仅记录来源布尔元数据，无Key值/指纹。业务码和响应SHA已安全保存，不记录可能回显Key的错误正文。

## 旧请求的财务核对如何处理

原99ad898cabbf40f48bfaae31ace34fad仍保持reserved3746、actual=NULL、http_429，原始reserved/settled收据字节/SHA及原halt记录均保留。新增billing_reconciliations和batch_halt_resolutions只记录有依据的财务处置，不把Token改成0，也不释放旧预算单位、不换batch/清账。

确认来源如实标为user_reported_platform_confirmation，文本为用户在本轮明确回复“平台明确说明未计费”；未提供平台账单ID，未冒充独立平台API核验。追加不可覆盖的财务核对/解除收据，先preparing，再持久写入并读回SHA后active。普通业务仍经过所有原有开关和验证闸门；只允许独立已授权的固定探测继续。

共享预留检查仅在核对记录和原始证据完整时认可财务已核对。新请求任何错误会使旧批次解除记录invalidated；本次1113确已触发。未知Token仍保留保守预算占用，未获新平台确认的费用继续阻止下一笔调用。

补充模块spending_reconciliation.py及回归覆盖无确认/非429/证据缺失或损坏/持久写失败、原始记录不变、重复操作不清次数、新失败重新熔断、正常成功可继续，以及第二次429必须获得第二份明确确认且保留此前解除收据。新模块加入API费用源码provenance。

## 验证与工件

调用前全量本地回归273 passed、4 skipped（32.42s），专项37项包含于全量；真实执行源在executed_source_checkpoint.tar.gz逐文件SHA读回校验后才联网。随后仅补齐第二次独立费用核对的本地回归和历史解除收据链接，不对新失败进行财务核对、不再联网；最终全量274 passed、4 skipped（33.85s），见final_pytest.log及verification.json。

工件目录：artifacts/industrial/enterprise_single_probe_20261108。

- single_probe/plan.json与authorization.json：精确新源码/端点计划，max_calls1、3746单位、原用户继续指令来源；已terminal。
- single_probe/*_http_error.json：HTTP429、业务码1113、response_sha256，未保存错误正文。
- billing_reconciliation.json：旧未计费确认来源及持久收据hash。
- real_attempt_summary.json、credential_source.json、readiness.json、preflight.json：实际网络次数与状态、凭据来源、安全闸门和数据核对。
- executed_source_checkpoint.tar.gz：真实执行时源码；source_checkpoint.tar.gz为完成本轮本地收尾后的恢复源码，不混同。

## 当前下一步

请企业管理员核对该Key所属企业/项目的欠费状态、套餐是否有效、有无可用额度以及超额按量付费设置；若后台显示套餐正常，将1113及调用时间/模型反馈平台客服。项目不自动充值、开通超额或盲重试。

新失败usage仍需平台记录或针对该次请求的未计费确认后核对，旧确认不能复用到新请求。再次联网需要明确有限的继续指令；不得复用本次已耗尽授权、清除熔断或换batch绕过。九用途ready仍0，候选语义验收/共同协议/正式训练状态保持。
