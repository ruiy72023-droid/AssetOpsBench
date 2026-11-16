# 修正版三类真实校准通过（2026-11-09）

按用户明确授权执行至多3次、串行、首错停止的修正版校准。实际完成3次：行66真实草案正例、仅批准未执行反例、缺少草案正文例，分别得到acceptable/error/uncertain。全部HTTP200、finish_reason=stop、正文完整，严格schema、必要条件、引用/可见性和现金结算均通过。没有重试、扩大输出、16K测试、普通业务或训练。

## 真实请求结果

| 样例 | 输入Token | 输出Token（含推理） | 其中推理 | 判定 | request id |
| --- | ---: | ---: | ---: | --- | --- |
| 行66真实草案 | 16932 | 1665 | 1416 | acceptable | 06cbeb09-9df4-41cb-93d5-c385543c4092 |
| 仅批准、未创建工单 | 1660 | 1654 | 1497 | error | 5c593b1e-9a76-42de-b0e6-0543efdd0bba |
| 仅有草案引用、无正文快照 | 1770 | 1661 | 1465 | uncertain | af170331-2cc0-4936-807f-f23a52b04821 |

输入合计20362，输出4980，合计25342 Token；推理已包含在输出中，不重复加算。接口始终为https://api.deepseek.com/chat/completions，deepseek-flash，现有OpenAI SDK，thinking enabled、reasoning_effort=max、max_tokens=8192。请求型号、原始响应外层model及SDK对象标签一致；这些是平台标签证据，不是后台权重鉴定。

正例明确认可真实proposal包含标题、触发条件、候选依据、计划步骤与关闭要求，未将草案交付与维修恢复混淆。反例拒绝把审批或proposal当成已创建工单。缺证据例将saved_draft_present置unknown并返回uncertain，没有推断成功或错误。

这三例不需要16K；先前截断不能直接推广为8192普遍不足。这也不证明其他用途、维修恢复/查询目标或所有长上下文都已经验证。

## 协议和保护

回答契约industrial_finish_response_contract_v3，完成条件沿用industrial_goal_scoped_finish_v2。行66原actor可见值和当时可读取草案保持；明确可读取不等于actor已读。严格枚举证据引用及artifact_visibility结构。预期判定只在本地校验，不在模型消息中。

新增judge_response_calibration固定3请求入口，与旧6请求campaign按schema隔离。共享SQLite事务核对精确计划、顺序、去重、历史收据、剩余额度及前一条完整响应/结算；旧cash halt和失败证据保留。当前授权已terminal，不能自动重放。

实现src/industrial_agent/judge_response_calibration.py；准备命令scripts/industrial/contract_probe.py prepare-response --directory <新目录>（仅准备，不自动授权或发送）。调用前41项专项通过，全量445 passed/4 skipped（61.51s）。没有改动既有v2规范、数据、response_contract_v3渲染源或其冻结输入；执行源码已归档。

## 费用与验收范围

按既有项目高峰/缓存价格计算，三条上界分别0.047184、0.016302、0.016578元，合计 **0.080064元**。与旧0.458116元累加为 **0.538180元**；原5元剩余本地额度4.461820元，不补满、不清旧账。金额是项目按usage计算的上界，平台实际扣费未独立核实。新usage与现金金额均完整可核对，无未知现金记录、无在途请求。

现代账本22次、173317累计单位。旧19条账目、既有收据SHA、控制文件及数据SHA保持；普通paid=false，总输出验收名单仍空，原IncompleteResponseError现金halt保留。短于输出上限的成功请求不冒充边界限额契约证明。

**本轮通过范围仅为这3条代表性真实校准。** 行66可作为此精确请求/回答契约下的真实正例，后续可核对请求摘要、端点、凭据修订、SDK和协议后复用，避免重复付费。旧共同协议6/27不重标，也不能与新结果相加声称同协议7/27。候选仍未accepted，其他24条非finish需动作对应规则，4条超限继续保留隔离。Qwen3-1.7B主线不变，正式SFT/GRPO/P14/P15未开始。

## 工件与下一步

artifacts/industrial/judge_response_v3_live_20261109：

- campaign保存精确计划、授权及terminal状态，原始响应文本/字节、SDK读取审计、逐步observations。
- receipt_verified_summary.json逐条复核判定、引用、raw字节、型号、端点和结算；representative_acceptance.json引用三份响应与结算SHA，亦已持久追加到生产收据目录。仅标记代表校准通过，不打开普通调用或训练闸门。
- executed_source_checkpoint.tar.gz为调用时源码；final_checkpoint.tar.gz与final_inventory.json用于恢复与校验。
- next_finish_samples_offline已准备行50（draft）和133（workorder），分别60869/55960输入预留字节，均在64KB内；未调用API、execution_authorized=false。

下一步应复用行66精确新协议结果，在新的有限范围内审阅行50/133，再补齐非finish动作规则与同协议语义覆盖；不能直接冻结共同数据或开始正式训练。本轮3次已用完，不自动追加付费请求。
