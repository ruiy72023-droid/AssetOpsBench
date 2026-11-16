# Draft-only finish审阅输入修正与一次真实验证（2026-11-08）

收尾记录日期：2026-11-09；本次API响应时间为北京时间2026-11-08 23:52:55，工件目录沿用启动日期20261108。

用户要求执行下一步：检查整理finish审阅证据和判断要求，必要时一次有依据的验证。继续Qwen3-1.7B，不切8B。本轮完成源快照复核、具体新输入与验证器、现金单次诊断保护、一次真实DeepSeek测试；没有扩大输出、关闭推理或恢复普通队列。

## 找到的歧义

行66原请求16417输入Token，通用pool引用审阅，8192输出全部reasoning，正文为空/length。要求虽为短JSON，但没有明确区分draft-only完成与维修/工单执行完成。原状态authorized_goal_kind=draft、禁止业务写入，含大量未来维修/反馈计划和未核实成因；这些未完成项不当然阻止“交付草案”。

更关键的是public_state()移除了专家proposal/execution全文，只保留摘要及full_result_ref，原输入没有草案正文。不能让Judge凭摘要假设实际草案存在，也不能要求它把draft任务当成维修闭环。Runtime.dispatch的draft finish条件是三专家结果齐备、无业务operations、实际保存的文本proposal存在，并禁止未决操作；没有要求完成维修或取得恢复证书。

只读查询源SQLite task_events，精确取状态版本95快照：工单专家完整result哈希233e60609f0c084fd7084e47456723b4d6ad3802638d8d57438f74657cb8f4e6，与原公开full_result_ref.result_hash一致，真实proposal和execution确实已保存。未使用finish之后的状态、隐藏成功标签或教师未来答案作新输入。

## 实际修正

新增finish_review.py，保留原original_actor_visible_state全部键值，改为直接JSON而非顶层pool间接引用；另列decision_time_available_artifact，提供当时read_expert_result可读取的proposal/execution，并明确这不证明协调者已读原文。传入goal-specific公开完成规则，分别核对版本、三专家、真实草案、零业务操作、无未决操作与原文不在原可见快照的观察缺口。

本地checker只核对这些直接可观察事实，不把其True/False结果作为答案传给Judge，也不预设verdict。模型仍可返回acceptable/error/uncertain，缺草案时不能因摘要或引用存在而判acceptable。哈希/版本错配拒绝；manifest SHA也须匹配1258候选原字节。新请求48395输入预留字节，原51250，未删原始可见证据，仍在64KB以内。

CLI增加prepare-finish离线入口；本次固定行66只允许一次，已有响应或attempt_result后拒绝再次准备。未来其他finish类型（workorder/maintenance/query）不套用draft条件，需各自规则与验证。本轮未修改在线Runtime业务判定或原SFT数据。

## 一次真实结果：不需要提高到16K

仍请求deepseek-flash，thinking enabled/reasoning_effort max，max_tokens=8192，标准DeepSeek端点、非流式、零自动重试。新请求与原失败body SHA不同，仅一次新协议验证。

HTTP200，返回外层model=deepseek-flash，finish_reason=stop；输入15220、输出1488，其中reasoning1307已含，合计16708Token。完整JSON通过goal_kind=draft、六项事实bool与引用集合验证，verdict=acceptable；理由指出真实草案在版本95已存在、没有业务操作，缺恢复证书不妨碍草案交付，同时明确原快照未内联全文、不能证明actor已读。

request_id=2dba8173-2c41-42f0-9765-e8ea1674d0d3。原始字节与SDK解析前后SHA一致；独立证据分级provider_label_matches_request，未声称能鉴定后台权重。原JSON在工件original_response.json。

这一次证明改进任务边界/证据组织后能在8192内完成，暂不必直接升16K。但这是一次新协议观察，不是统计性因果实验；不能声称旧失败唯一原因已经确定，也不能保证所有finish都够。新增了当时可读取的审阅证据，不能冒充原actor已见，所以不将此结果自动并入原27样本共同协议统计或替换原失败。

## 原5元额度内的单次诊断

保留cash_halts原IncompleteResponseError、旧费用、5元limit/policy id/有效期，不清账或重开整个额度。新增cash_resumption_attempts，只有精确新body、源修复审计SHA、既有失败响应SHA/原reservation、原费用上界346728微元及当前批准计划一致，且本阶段无未知费用，才允许此一条changed-input诊断。输出仍8192，不能借此扩输出。每个旧失败reservation最多一次诊断，重试/普通请求仍被旧halt拒绝。授权现已terminal，cash halt仍在，paid=false。

本次按官方闲时价估算0.021172元，按高峰用量保守记账0.042344元；未查平台实际扣费。原阶段现金上界累计0.389072元，原5元尚余4.610928元但仍受halt；没有充值/新5元补满。17条旧reservation和reserved/settled收据SHA逐项保持，现代累计18次138029保守单位，旧未知7492和原历史账不清除。

## 验证与剩余闸门

全量353 passed、4 skipped（41.07s）；收尾manifest/财务/finish源保护专项14 passed。覆盖草案缺失不能被摘要代替、哈希/版本不符拒绝、单次诊断不删halt/不能重复、费用/原请求/新body/源审计匹配。CLI help正常。执行前37份源码/packet/audit/配置归档SHA读回，新代码和真实请求均保留。

原27共同协议仍6条acceptable；本次仅一条新goal-scoped审阅结果，不自动重标为7/27。4条超限继续隔离；候选未accepted，普通九用途仍未ready，SFT/GRPO/P14/P15未启动，1.7B优先级保持。

下一步可将goal-scoped审阅规则与decision-time原文读取协议版本化，补对照案例/不同finish目标的反例和可观察性检查，再准备剩余样本；正式共同协议冻结前保留新旧观察区别。不得恢复旧失败原样重问、删除现金halt或把本次改成全局训练验收。

工件artifacts/industrial/finish_review_v1_20261108，含packet/source_audit、原始响应、证据核验、terminal授权/单次现金诊断、旧账保全与测试日志。官方价格依据：https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ 。
