# GLM-5.2 标准路由与分阶段验证（2026-11-08）

用户授权：修复输出预算/首次复杂验证问题，仅将GLM-5.2改成标准API，其余调用保持；进行一次微小型号核验。未授权自动运行结构化/长上下文审阅或重试。

## 已实施

- 当前profile `configs/industrial/api_zhipu_split_routes_20261108.json`：glm-5.2单独使用 `https://open.bigmodel.cn/api/paas/v4/chat/completions`；glm-5.3与glm-5.3-flash继续Coding `/api/coding/paas/v4/chat/completions`。Provider、固定探测、有效运行配置及provenance均按型号记录实际端点，无回退。
- Judge去除活动入口的1024硬编码，统一从controlled YAML读取judge_max_new_tokens=2048，明确标记待校准。共享2048上限未扩大，thinking enabled/reasoning_effort max未改。2048只是下一轮有限校准额度，**并未证明真实审阅充足**；若不足，停止并根据证据重新评审协议，禁止自动扩大重试。历史被冻结的1024请求仍保留作为失败证据，不能恢复执行。
- 新增judge_stages.py，强制identity（微小OK）→structure（微小合成JSON）→review（代表性、不同于旧失败候选）。每份计划严格最多1请求；后阶段必须有当前profile/Key revision/预算/阶段源码匹配且原响应SHA、端点/外层型号、结算收据有效的前阶段通过证据。已通过则复用，不反复付费。
- 旧混合首批prepare/execute入口停用；CLI缺stage明确拒绝。普通Judge还需review阶段证据及原总输出、用途、财务闸门，不由微小探测自动放行。型号检查先于截断decode，所有实际usage先结算。
- 当前Coding账户无限声明保留，**不外推到标准API**。标准Judge普通使用的账户额度仍待确认；仅当前用户明确授权的有限诊断可在同批共享保护下执行。旧未知占用/原账本/halt保留，没有清旧账、换batch或充值自动恢复。

## 一次真实核验

实际URL：`https://open.bigmodel.cn/api/paas/v4/chat/completions`。
实发body model=`glm-5.2`，max_tokens=2048，2条微小消息；wire SHA与冻结请求匹配。
HTTP200；**响应外层model=`glm-5.3`**；finish_reason=stop，正文OK，无截断。
输入26、输出4（其中reasoning1，已含于输出），总30 Token。
request_id=`20261108210709fd54802e16a04db1`；reservation=`2eb1f01a8d494f7c9150942f8a27eaa6`。

因型号不一致，identity未通过，未生成任何阶段/预算/语义/训练accepted。程序已停止，授权已terminal；本轮恰好1次，0重试，0结构化/真实审阅，其他两型号0新增请求。不能仅凭外层model字段断言后台权重或5.2全平台下线；可持request_id向平台核对该Key的标准端点型号支持及model标注/路由规则。

## 验证与保全

本地全量：305 passed、4 skipped（34.75s）；首次新增fixture/旧测试冲突修复后通过，失败日志保留。收尾只读就绪检查9用途0ready。实际执行前102份源码/配置归档SHA读回验证；实发请求、脱敏响应、结算/旧历史对比独立落盘。
现代bootstrap账本累计6次、15720保守单位（其中旧未知7492仍占用），本次实际30；原5条reservation与reserved/settled收据SHA均保持。paid=false，总输出白名单仍空，generation_calibrations仍空。

工件：`artifacts/industrial/judge_standard_stages_20261108`。preflight只读核验原1354/候选1258 SHA及本地服务/环境；没有恢复或重置数据库、重装、下载、训练。旧教师/候选/容量恢复诊断继续可追溯复用；候选未accepted，正式SFT/GRPO/P14/P15未完成。

下一闸门：明确glm-5.2在标准端点仍返回glm-5.3的原因，验证独立5.2能力与计费/账户范围。身份未过，不付费扩展JSON、长上下文审阅。上下文/真实任务预算是否充分仍需后续分阶段校准，不能声称已解决。
