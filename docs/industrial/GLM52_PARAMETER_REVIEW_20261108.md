# 对照GLM-5.2官方完整参数的复核（2026-11-08）

用户要求完整阅读https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2并重新判断项目调用问题。本轮仅官方文档浏览及本地工件读取，未调用模型、未改型号/推理/额度或重发已失败案例。

## 参数与产品边界

官方GLM-5.2页面的基础HTTP示例明确使用https://open.bigmodel.cn/api/paas/v4/chat/completions，model=glm-5.2、thinking.enabled、reasoning_effort=max、max_tokens65536、temperature1.0；页面列出1M上下文/128K最大输出。65536是复杂任务调用示例，不是所有请求的强制输出额，更不应据此恢复16K/32K全量审阅。

本项目使用企业Coding套餐Key及用户指定的https://open.bigmodel.cn/api/coding/paas/v4/chat/completions。此地址符合Coding Plan Chat Completions指南，不能因为标准API示例地址不同就擅自切回标准端点；但标准模型页的能力介绍也不能充当当前套餐/Key可精确访问5.2的证明。两种产品端点的可用型号与计费范围需分别核验。

实发参数model=glm-5.2、thinking={type:enabled}、reasoning_effort=max，与5.2示例一致。temperature0在对话补全允许的[0,1]范围；stream=false对应文档基础非流式用法；官方结构化输出文档明确以glm-5.2演示response_format.json_object。使用现有httpx直接发送JSON/Bearer与官方curl形式兼容，无需为此重装SDK。此次Judge为单次请求，无工具历史往返，故不能归因于历史reasoning_content缺失；现有多轮Provider/专家编码保留原始assistant reasoning字段。

参考：https://docs.bigmodel.cn/api-reference/模型-api/对话补全 、https://docs.bigmodel.cn/cn/guide/capabilities/struct-output 、https://docs.bigmodel.cn/cn/guide/capabilities/thinking-mode 。

## 确认的项目问题

1. 输出预算没有与审阅负载/推理强度相匹配：实发max_tokens1024，输入6701，报告输出1024（推理1019）、正文0、finish_reason=length。它证明本次收到的响应在此预算下无法完成审阅，不能把它当作模型审阅能力失败，也不能归因于平台只支持1024。尤其响应标注5.3，不能据此声称已测得真实5.2的最低预算。该1024是本项目的暂定值，格式合法不等于任务充足。
2. 首次验证5.2就混入真实候选审阅/池引用解码/JSON约束，验证顺序不够经济、原因隔离不够清晰。更合适的是先用微小请求确认返回型号和usage，再分别测结构化输出和代表性长上下文；复用已成功的基础接入证据。不能反复付费重问已确认的原失败配置。
3. 型号诊断顺序原先晚于decode，截断异常先抛出，遮蔽响应model不一致；该程序诊断问题已在此前收尾修复，原日志保留。

## 独立的型号标注问题

实发body的model为glm-5.2，wire_body_sha256与冻结计划匹配；原始响应外层model为glm-5.3。客户端没有覆盖/回退，两条教师/Judge响应ID不同，排除已检查范围内的项目配置覆盖和串包。证据见account_quota_calibration_20261108/model_identity_audit.json，request_id=2026110820111212f0e378a1b2487e。

响应外层字段不一致不能由temperature0、max_tokens1024或非流式本身解释；但仅凭字段也不能证明后台真实权重、5.2全平台下线或套餐自动映射。官方仍展示5.2调用及结构化输出示例，当前Coding Plan页面则明确介绍5.3/Flash，没有给出5.2下线/自动映射的明确规则。精确的套餐服务/标注契约仍待提供方确认。

因此修正“调用没问题”的过宽表述：传输/字段格式未发现错误，输出预算与验证顺序确有需要改进之处；实际型号契约未通过。先明确可用Judge身份，再版本化、有限预算地分层校准；不自动换模型、关闭推理、照抄65536或重试原1024失败案例。
