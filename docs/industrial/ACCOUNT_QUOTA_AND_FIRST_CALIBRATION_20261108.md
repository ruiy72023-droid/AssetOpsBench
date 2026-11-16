# 账户额度配置与首批校准实际结果（2026-11-08）

当前用户确认：5小时无限积分、每周无限积分、超额按量付费开启；以后可能更换有限制的Key/平台，所有限制入口必须保留。已实际接入账户窗口策略，按最多3次首批串行校准执行，遇第二次异常停止，不自动扩额或恢复旧队列。

## 当前账户与有限配置入口

实际配置保存在`/opt/data/private/industrial-persistent/api_spending_control.json`：`account_quota_required=true`，`account_quota.windows.five_hour/weekly`均为`mode=unlimited, limit_points=null`；`overage.enabled=true, max_extra_cny=null`。来源是user_confirmation，不冒充平台独立核验；代码没有修改平台后台超额设置。

新增`account_quota.py`将账户窗口与项目止损分离。项目仍共享20次/500000保守单位、单次输入64000字节/输出最大2048、单在途、首错停止、无自动重试。无限只适用于当前两个账户窗口，不是无限请求或无限单次输出，也不是普通任务放行；paid仍false，9用途ready仍0。

策略绑定精确API profile SHA和受控Key文件的非秘密revision元数据（mtime_ns/size），不读取Key、不记Key指纹。更换Key/profile或环境凭据覆盖会使旧声明失效，在发送前要求重新核对；不把当前无限声明继承到新来源。

有限模式入口保持在同一窗口对象：`mode=limited`、`limit_points`、`start_unix/end_unix`、`window_id`、`baseline_reference`。还需显式填写`point_coefficients`中每个型号的input/cached_input/output积分系数及`point_coefficients_source`。示例为`configs/industrial/account_quota.example.json`，故意不能直接运行。

有限模式先按输入字节上界/输出上限、无缓存保守估算积分（微积分整数），在原本地SQLite事务中跨进程预留，真实usage结算并扣除已报告缓存，未知用量保留预留。窗口不自动补满；过期/未知系数/缺基线均阻止调用。窗口额度是从记录基线起的新本项目保守允许额，不是自动读取的平台余额；不能保证其他客户端的账户消费。

人民币超额上限入口`max_extra_cny`保留，但非null时目前明确阻止，直到定价/真实费用契约具备；不会把Token预留或积分冒充人民币硬封顶。`overage.enabled`只记录用户确认的后台状态，客户端配置不能替代平台扣费开关。

## 有限首批实际调用

首批计划最多3请求，总代码预留37879单位，所有源/数据/请求体绑定SHA，执行前冻结源码并逐文件读回。使用同一账本和batch，旧两个429/7492保守预留仍留存；一个已成功Key测试也保留。仅对明确批准的三份固定校准输入作有限预留，不解除普通财务闸门或重开旧队列。

| 用途 | 请求型号 | 输出上限 | 实际响应 | 结果 |
| --- | --- | ---: | --- | --- |
| 教师原生工具接入 | glm-5.3 | 2048 | glm-5.3，205输入/13输出 | 正确synthetic_echo(7)，218 Tokens |
| 待审候选Judge | glm-5.2 | 1024 | **glm-5.3**，6701输入/1024输出，其中推理1019 | finish_reason=length、正文0；无可用判定且型号标注不符，7725 Tokens |
| 专家上下文/引用池理解 | glm-5.3-flash | 2048 | 未发送 | 前一步异常触发整批停止 |

本轮实际2次请求、7943总Tokens（输入6906/输出1037，推理不重复相加）、0重试，unused第三次不自动续发。新用量均按真实usage结算，现代bootstrap账本累计5次、保守占用15690；旧原始收据/unknown token及旧账不清零。授权已terminal。无限积分并未掩盖型号与输出契约问题。

Judge使用原18条待审抽样包中第一条（候选row328，sample_hash见工件），不是1354全量复审，也不是重问已确认异常。没有把截断判定记作候选语义通过。该案例的失败finding已持久记录，准备器拒绝按原配置再次付费发送同一失败案例；后续需要先修订协议和确认型号。

## 型号复核与文档结论

用户要求复查是否项目设置问题。已核验真实执行的源码归档全部成员SHA及与plan中cost guard一致；实发JSON的body SHA与冻结计划一致，Judge确实是`model=glm-5.2`，无客户端型号覆盖/回退、无环境代理/重定向。教师与Judge响应request_id不同，不是客户端串包。

Judge request_id：`2026110820111212f0e378a1b2487e`。完整证据在`model_identity_audit.json`及对应脱敏response receipt中。只能确认服务返回的外层model字段为glm-5.3，不能仅凭该字段证明后台真实权重型号或“5.2全平台下线”。

[官方如何切换模型](https://docs.bigmodel.cn/cn/coding-plan/latest-model)列出Coding Plan当前GLM-5.3/Flash，以及Chat Completions用coding/paas/v4、Codex的Responses用api/v1。我们的Python HTTP调用符合前者；不是因为由Codex编写就应改用后者。该页没有明确声明5.2下线或5.2自动映射5.3。[官方5.2页面](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2)及[迁移指引](https://docs.bigmodel.cn/cn/guide/start/migrate-to-glm-new)仍存在，也不能据此保证当前套餐可独立访问5.2。

执行时先触发截断检查，异常类型只显示IncompleteResponseError；复核原始响应才识别型号标注异常。已把Provider及校准入口的型号检查提前，避免截断遮蔽型号问题，未改写原执行日志。这个诊断顺序问题不等于客户端把5.2换成了5.3。

## 验证与恢复

调用前全量296 passed、4 skipped（34.38s）；之后补已知失败防重发、系数来源校验与型号诊断顺序，全量298 passed、4 skipped（34.00s）。专项60项包含于调用前全量，不相加。测试全为本地mock/scripted。

工件`artifacts/industrial/account_quota_calibration_20261108`含控制快照（无Key）、原历史快照、冻结计划/terminal授权、原始脱敏响应、真实汇总、Judge失败finding、型号审计、回归及执行/最终源码检查点。代码入口为`contract_probe.py prepare-calibration`，不是普通业务解禁。

下一步先确认当前Key/套餐的glm-5.2响应标注或服务路由，保持“不静默换指定型号”；同时1024输出未形成有效审阅，不能单纯把请求ID改为5.3或无限加输出就继续。若后续决定换Judge，需显式版本化型号与评测协议并报告与教师同模型的相关性，不伪称独立5.2审阅。未确认前不再发送同一失败测试；无依赖的数据/证据审计继续复用，候选NOT_ACCEPTED、正式SFT/GRPO/P14/P15状态不变。
