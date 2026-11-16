# max_tokens=1024与17548输出的核查

结论：未发现客户端漏传1024或把它改成17548。历史同一请求的原始usage确实报告17548，其中reasoning17362，非推理差额186。不能把max_tokens=1024称为该网关已经验证的“全部计费输出硬上限”。本项目此前未验证网关语义且接受超限响应、继续发后续请求，这是费用控制缺陷；现在阻断，但平台真正总输出约束尚未修复/验证。

## 原始证据

原文件`/opt/industrial-runtime/runs/env_bm_e71a538ccb08cf569d1d/coordinator.api.jsonl`：第56行，2026-11-05 01:08:06.397207+08:00，request19，payload顶层max_tokens=1024，未包含其他输出长度字段或显式推理开关。第57行raw_response、第58行response是同一次响应的两种日志，response id相同；本报告未将两份usage相加。

usage：prompt30074、completion17548、total47622、reasoning17362；finish_reason=stop。可见答案651字符，reasoning_content78347字符。186是服务端completion减reasoning的Token差值，不是把字符数当Token数，也不是另加reasoning再次收费。

已读原始记录并保存行号/时间/响应ID/文件和记录SHA到`artifacts/industrial/output_limit_investigation_20261105/historical_request_19.json`，不另存请求正文、推理正文或密钥。

全历史已知usage中：DeepSeek5114请求、2276次completion超请求上限，这2276次全部completion-reasoning不超上限；Qwen8326请求、468次超限，其中467次差额不超，另1次8192上限差额8194（多2）。GLM176次已知usage未发生completion超请求上限，但存在满16K/32K推理截断。模式强烈支持DeepSeek/Qwen路径的限额可能只作用最终答案，或网关转换了参数；这是推断，无法仅从客户端证明网关内部逻辑或计费实现。

## 客户端核查与实际修改

Provider用httpx直接POST json=body，不通过OpenAI SDK，无自动重试/模型替换。body先合并每调用options，再检查预留、记录请求并交HTTPTransport；运行时传入较小max_tokens时会正确覆盖Provider默认2048，不能只看构造函数默认值。新MockTransport直接断言HTTP Request.content的JSON值，分别实测512/1024覆盖2048默认，没有实际付费请求。

新增wire_request_verified只记录实际序列化body的SHA和max_tokens，便于以后对比记录与HTTP客户端出站值；不记录Authorization。它不是服务端收到的抓包证明，无法证明中间网关未改写。

新增OutputLimitExceeded：保存原始响应/真实usage后，若completion超过本次max_tokens，禁止把动作交给dispatcher；finally仍结算完整usage并熔断共享批次。Runtime立刻FAILED_BLOCKED，不触发无效动作重试；streaming probe同样拒绝超限完成。拒绝并列未验证max_completion_tokens/max_output_tokens参数和n>1，避免多种长度字段冲突或多completion超预留。

持久控制新增total_output_limit_validated_models=[]。普通paid调用需要paid_api_enabled=true且该精确模型总输出契约已验证，目前三个模型均未获验证；单独充值或打开开关不能恢复普通批次。后续若平台提供专用推理预算参数，要另存模型/网关/参数版本与受控验证收据，不能凭其他厂商文档直接加一个参数便宣称有效。

现有熔断只能阻止后续请求，无法撤销首次服务端超限的费用。当前保持暂停且不做任何付费探测。

最终回归38 passed（含HTTP序列化、1024->17548响应拒绝、只发1次、第二次熔断、实际47622账本保留、未验证契约即使paid开关打开也不发请求）。日志`artifacts/industrial/output_limit_investigation_20261105/regression_final.log`。mock测试验证本地控制行为，不代表真实网关限额已经通过。

## 接口说明核查及尚待确认

DeepSeek官方Chat Completions文档将max_tokens描述为生成Token上限，其Thinking Mode文档说明推理默认开启、独立返回reasoning_content。但本项目实际调用Paratera的DeepSeek-V4-Pro-0813，官方直连接口参数与该聚合网关不能视为同一契约。本次未找到该精确网关/模型关于推理计入max_tokens的公开权威说明；不认定“推理超限是正常现象”。

参考：https://api-docs.deepseek.com/api/create-chat-completion/ 和 https://api-docs.deepseek.com/guides/thinking_mode/ （2026-11-05查阅）。待平台确认：max_tokens是否覆盖推理、是否需要max_completion_tokens或独立thinking预算、usage输出是否与计费一致、超过请求总限额的原因。已准备无密钥/无业务正文的问题单，未对外发送。
