# 真实有限校准首条截断停止，修正版仅离线准备（2026-11-09）

用户授权“小量、串行真实正例/反例/缺证据校准，通过后继续语义抽样”。本轮实际仅发送1次DeepSeek请求，首条截断后停止；没有新增语义通过，也没有进入训练。

## 执行范围与真实结果

固定上限6次：3条校准（正例/反例/缺证据），全部成功后才处理真实finish行50/66/133。维持deepseek-flash、官方DeepSeek端点、OpenAI SDK、thinking enabled/max、8192输出上限；原5元额度共享、预算不补满、ordinary paid=false。6次全部最坏费用预留按既有2/8元每百万的项目价格计算为0.764744元，不是平台人民币硬封顶。

首次本地启动在账户额度检查阶段阻塞：新用途名称未衔接现有有限judge_stage_probe通道。没有预留、没有HTTP请求/费用。修复用途衔接并增加“独立Judge未知额度仍阻止普通调用”的测试后，另存campaign_r2执行；没有把智谱无限声明复制给DeepSeek。旧计划已terminal保留。

2026-11-09 01:51:13（北京时间）首条真实请求结束：

| 字段 | 结果 |
| --- | --- |
| 实际请求/响应外层model | deepseek-flash / deepseek-flash |
| 实际URL | https://api.deepseek.com/chat/completions |
| request id | 8255ab08-b092-4dfd-8f2c-bf4cc085c9a8 |
| 本地reservation id | fd063685562c496581267c0370c28e3f |
| HTTP / finish_reason | 200 / length |
| 输入 | 1754 tokens，缓存命中0 |
| 输出 | 8192 tokens，全部为推理，正文为空 |
| 合计 | 9946 tokens；推理已含于输出，不重复加算 |
| 校准结果 | IncompleteResponseError，未通过 |
| 后续请求 | 其余5次未发；未重试、未扩大上限、未换模型/关闭推理 |

真实反例和缺证据验证尚未发送。原v1行66的成功结果不重标为v2结果；本轮也不能证明所有finish协议或8192预算足够/不足。

## 本地发现与实质修正

这次正例选择不够严谨：43例原是必要条件验证集，其中draft正例仅有占位title和unverified状态；“非空proposal”的本地断言不能使其成为完整语义正例。原始响应中的诊断内容反复讨论标题是否足以交付草案，与该歧义一致；不能据此认定它是截断的唯一原因。

另发现回答契约的信息缺口：原schema仅规定artifact_visibility为object、evidence_refs为string数组，而后台严格要求具体键、字符串值及引用集合。模型没有获得同样明确的结构约束；此次尚无最终正文，不能将潜在引用错误冒充已发生的最终答案错误。

保留v2规范、源码、样例和旧工件原样，另存 **industrial_finish_response_contract_v3** 离线候选：

- 下一轮正例选用行66真实、完整、决策版本95可读取的草案，不再使用占位标题作为语义正例；保留原actor可见状态及“可读不等于已读”的界限。
- response schema明确所有可引用ID；visible_state表示原actor视图，禁止凭空增加字段路径引用。
- artifact_visibility枚举实际artifact键、精确字符串取值、必需字段与additionalProperties=false。
- 新增response_contract_id绑定新回答契约，完成条件仍沿用版本化v2；区分“草案存在”和“内容足以满足目标”的独立语义判断。
- 输出仍8192、推理仍max，未改变API方法或启动普通业务。新版只准备输入，remote_validated=false、execution_authorized=false。

实现：src/industrial_agent/judge_review_response_contract.py；本地准备入口：scripts/industrial/prepare_finish_response_contract.py --output <新目录>。工件proposed_response_contract_v3含3条请求与独立local_expected_not_sent；预期判定和本地条件结果不写入模型消息。3条输入53985/7550/8004字节，均在64000上限内。

## 费用、状态与验证

本轮保守现金上界：1754×2/百万+8192×8/百万=0.069044元。原累计0.389072元变为0.458116元；原5元剩余本地额度4.541884元，仍被现金熔断保护。平台实际扣费未独立核实。本次usage完整，不是未知用量；cash未知记录0，停止由输出截断触发，结算保留相同失败原因。

现代账本19次、147975累计单位，旧18次行和全部既有收据SHA保持。原IncompleteResponseError现金halt保留，旧单次恢复记录保留；本轮授权已terminal，不自动使用剩余5次。控制文件SHA未改，paid=false、输出验收名单仍空。原始1354/候选1258数据SHA未改，候选未accepted、共同旧协议6/27不变、1.7B主线及未正式训练状态不变。

53项调用前guard专项通过；账户策略修复后的全量427 passed/4 skipped。回答契约修正后全量436 passed/4 skipped（57.07s），结果见artifacts/industrial/judge_protocol_live_20261109/final_pytest.log；独立核对汇总见receipt_verified_summary.json。原始响应（含原字节及请求端点）、执行源码、审批与计划已保存，无凭据回显。

下一闸门仍是修正版有限真实正/反/缺证据校准；本轮首错停止后不继续付费。通过后再审阅3条finish候选，24条非finish仍需动作对应协议；4条超限样本不删除。不得把修正版本地通过当成远程验收，也不得直接进入共同数据冻结或正式SFT。
