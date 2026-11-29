# BASE9 集中修复与 v2 冻结验收

日期：2026年11月20日。工作分支：`industrial/system-normal-restart-20261120`。

本轮完成交接要求的集中工程修复。新协议为 `system_goal_agents_v2_20261120`，保留 LangChain Agent、LangGraph、领域服务、精确审批、执行网关和真实恢复标准。没有改模型权重、思考强度、任务、单任务预算或上下文上限；没有用参考维修脚本替代生产中的模型决策。

## 旧运行的实际核对

完整读取了 `BASE9_FAILURE_REVIEW_AND_REPAIR_HANDOFF_20261120.md`，并读取三项的 raw、result、error、Agent 审计、检查点及运行目录中的操作账本。只读核验脚本是 `scripts/industrial/audit_base9_repair_20261120.py`。

证据在 `artifacts/industrial/system_agents_20261120/repair_v2/engineering/closed_failure_evidence.json`：对旧包全部文件逐个计算 SHA256，检查关闭文件绑定的 summary，比较实时运行目录的 operations 表与原 raw。三项的 unknown_usage_calls 均为零，第三项确为发送和预留之前的 128363 字节拦截。旧操作 `system_415c7060753c43b1` 仍关闭；两个旧教师包仍未 started。

核对时只有 CouchDB 领域服务及原始8B本地推理服务，没有活动的模型任务执行器。为落实实际 token 预检，闲置的本地服务使用同权重、同上下文及同采样配置重载，旧服务审计保留，重载记录及新审计另存 engineering。只调用了分词端点，未请求模型生成。

原基线结论仍为：只尝试3项，完整成功0项，普通质量失败2项，工程停止1项，余6项未启动。不能报告为同协议0/9。审计中的 coordinator_decision_input 包含预算拦截前的尝试，因此前两项分别可见61条输入记录；真正发送的协调请求仍以原 model_request、响应及用量记录为准。

## 修复后的契约

| 范围 | 实际修改与约束 |
| --- | --- |
| 动作闭环 | 每个高层动作及批准后的执行均生成持久 action_feedback，含动作、参数、状态、操作及证据引用、新事实和未满足条件。近期4条反馈常驻，小结果完整保留，大结果指向原始审计；read_record 支持按ID读取原始决策、模型请求和工具反馈。无关成功读取不会把未解决阻塞冒称已解决。 |
| 方案生命周期 | 草案来源节点先是 pending。本次具体方案只能由其实际 producing delegation 的合格内容绑定为 ready，不继承上次报告；已执行方案再次审批返回 already_executed 和原回执，不再产生效果。报告返回 accepted/partial、被拒声明、规范事实及方案可提交性。错误资产、引用、权限和必要事实不因部分接受而获得审批；无关候选文本格式错误可以单独拒绝。 |
| 循环限制 | 新图真实执行连续拒绝3次和无相关进展5次上限，计数保存在持久 journal。相关新适用资料、有效方案、实际效果、业务状态及合格恢复样本构成进展；纯读取、重复来源、版本号和措辞变化不构成进展。NoProgress 归普通质量失败，跨任务继续；Conflict、未知效果或未知用量立即停止。模型主动报告未完成也归质量失败。 |
| 检查事实 | 已核验的实际任务设备回执通过统一 register_receipt 登记一次，显式 sim_get_operation 重入复用同一证据，不制造新检查。登记审计标明 gateway 来源及 model_tool_call=false。事实校验绑定操作、任务、资产、执行状态、payload、检查类型、检查代码、源版本及内容哈希；领域准入与原始状态评分共用验证函数。机器断言来自代码和回执，解释文字单独保存在 accepted_facts 和审计，不以中文逐字复制作为入口。错误代码或无支持引用仍拒绝，不自动改正根因。 |
| 上下文 | 协调者、专家初始输入和 sim_read_state 回填均展示最近3条原序观测；原101条等完整观测保存在业务存储及证据，完整读取必须显式请求。证据常驻目录16条，历史目录可分页。LangChain wrap_model_call 审计并应用当前状态投影；适配器和实际远端请求共用 request_body 进行完整字节核算。GLM活动工具回合的 reasoning_content 和配对保持原样。活动回合仍超限时有审计地结束本次委派，不截断、不自动重开或重置预算。 |
| 本地预算 | 本地服务按实际模型 tokenizer/chat template 提供 /v1/tokenize，客户端在推理HTTP之前核对真实输入 tokens 加输出预留。实际推理边界也继续拒绝超限。新运行拒接缺少预检能力的旧服务。未发送的预检失败释放本地预留。 |
| 恢复采样 | 协调者可选择 collect_recovery_window。该事务最多3次单tick真实时间推进，每次真实读取、验证、计量并审计；只读工具不推进时间。完整不合格窗口不会获得证书，不选择清洗或调参。只有原 CompletionVerifier 能签发证书；工单COMP与整个公开目标仍单独验证。过期证书与当前有效证书分开呈现。 |

知识时机评分也已核对公开要求：适用知识须先于实际处置执行；单纯停机或检查可以在前。`normal_raw_state_v2` 继续要求真实观察、适用OEM与项目来源、必要实际处置、公开目标、真实多时刻恢复、准确审批及完整工单链。引用覆盖不等于语义正确，仍需独立整条审阅。

## 工程回归证据

最终接受的报告：

- `repair_v2/engineering/accepted_system_regression.xml`：54项系统回归。
- `repair_v2/engineering/domain_scoped_regression.xml`：135项领域、预算、审批、网关、评分及已有上下文回归。
- `repair_v2/engineering/context_reference_regression.xml`：对最终完整观测引用、未知效果阻断和跨任务行为的3项追加复核，不另计为新增用例。
- `repair_v2/engineering/accepted_runs/`：本轮系统回归的新隔离运行 raw 与原始Agent审计，明确标记 SCRIPTED_TEST_ONLY，不计模型成绩，也不进入教师示范。
- `repair_v2/engineering/real_case03_context_replay.json`：真实第三项拦截请求离线重放，从128363字节降至75496字节，上限仍128000；原 reasoning_content、tool_calls、tool_call_id 完全相同，外部模型请求为零。
- `repair_v2/engineering/local_token_preflight.json`：实际已加载8B服务的24个输入tokens及4096输出预留核对，未执行生成。

覆盖包括重复审批无新效果、审批暂停和重开、回执去重、草案不能继承旧报告、部分报告和必要事实拒绝、合法检查及六类错误支持反例、101条观测与38231字节推理、超长活动推理无重发、GLM工具配对、本地真实token预留、跨任务质量继续和工程停止、未知效果阻断新模型调用、不合格恢复窗口，以及三种机制和替代合法顺序的7条完整工程闭环。完整闭环由脚本模型明确选择业务路线，仅证明工程可达。

另一次扩展回归报告 `domain_regression.xml` 保留了122通过、2失败的原始结果。失败的两个旧 `test_glm_boundary_budget_pilot` 测试复制了历史财务批次，该批次因既有财务暂停被拒绝，未发送请求。本轮没有修改历史财务闸门或账本；接受的135项报告使用本轮相关的领域范围，新增 ScopedProvider 则由 MockTransport 单独验证真实请求体、推理保留、已知截断和未知用量分类。所有中间失败报告及隔离测试记录保留。

## 冻结范围与实际授权差额

冻结入口：`scripts/industrial/freeze_repair_v2_20261120.py`。它要求上述两份通过报告后才准备新包，复制实际源码、配置、测试及本文，逐项哈希。最终范围以 `repair_v2/protocol_freeze.json` 为准，运行源码另存 `repair_v2/frozen_source/`。

| 新包 | 固定任务数 | 父包 | 新增任务尝试 |
| --- | ---: | --- | --- |
| repair_v2/base_dev9_frozen | 9 | 旧关闭的base_dev9_frozen | 额外重测normal_dev_01至03；另外6项从未启动 |
| repair_v2/teacher_canary_frozen | 3 | 旧未启动的teacher_canary_frozen | 任务不增加，绑定新协议及新操作身份 |
| repair_v2/teacher_collection_frozen | 18 | 旧未启动的teacher_collection_frozen | 任务不增加，固定尝试，不采到成功配额 |

已读取旧 current_operation_grant：当时授权原文为“允许三个新操作按上述范围执行”，旧包将授权绑定到原操作ID和原manifest。新包保留父ID、父manifest及旧grant哈希，但不移植旧grant。实际增量是前三项3次重测：单任务API上限120次、tokens上限1280000，对应增量上限360次API、3840000任务tokens。三个新包合计30次固定任务尝试，上限3600次API、38400000任务tokens；上限是硬预算，不是预计实际支出或零费用声明。

新包均未 started、未获新 current_operation_grant，未发起新模型任务；`commands_after_authorization.txt` 列出授权绑定及准确执行命令。待一次性确认增量并绑定新包后，教师3条和8B完整九项独立执行、独立核算，教师高正确率不是运行九项的门槛。任何普通质量失败继续其余既定任务，工程、未知或用户停止立即停止后续操作；旧execute始终关闭。

外部语义审阅原先未授权，本轮也没有外发审阅。真实候选产生后，已有 review_system_episodes/run_system_reviews 会先生成来源哈希绑定、精确请求体和预算的可执行包，再按实际新增范围核对授权；当前不以尚不存在的轨迹冒充具体审阅包。

教师有合格完整示范后推进既定18条、独立整条准入及SFT。导出器拒绝混合/缺失协议、脚本模型和dev/test；SFT预处理已接受v2协议。仍须冻结合格实际数据、训练配置和有限验证集检查点选择规则。原始8B达到3/9不是训练前提。没有合格新示范时不能宣称已完成SFT，本轮也没有启动训练或改原始权重。

本轮实际模型结果没有增加：旧3项0成功，6项未启动；新完整九项及教师任务等待上述实际增量确认。因此既不宣称达到3/9，也不以54/135项工程通过或7条脚本闭环替代模型成功。

## 协议核对依据

按实际安装的 LangChain 1.5.2、langchain-core 1.8.4、LangGraph 1.2.24 核对中间件接口。智谱官方要求交错工具思考保留 reasoning_content，且GLM-5.3/FLASH不能关闭思考；本轮未删除这些字段或改思考强度。依据：[智谱思考模式](https://docs.bigmodel.cn/cn/guide/capabilities/thinking-mode)、[智谱深度思考](https://docs.bigmodel.cn/cn/guide/capabilities/thinking)、[LangChain短期记忆](https://docs.langchain.com/oss/python/langchain/short-term-memory)。实际代理请求体及响应仍以原始传输审计为准。

本地8B当前未启用动态YaRN：实际profile的 model_overrides 为空，模型config的 rope_scaling 为null，服务上下文32768，输出预留4096，FlashAttention 2。相关实际身份记录在 local_token_preflight 和重载记录中。
