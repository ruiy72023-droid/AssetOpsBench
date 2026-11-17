# 固定补采暂停、软件缺陷修复及恢复节点（2026-11-17）

最新实际状态：`normal_teacher_ac98e917d121` 已按连续两项完整失败的规则暂停，第三项未启动。67请求、1104609已知tokens，当前operation未知0／在途0；全局历史6条未知另列。无合格完整episode，无新增训练行，未重跑失败或重开旧execute。当前仍在第3步修订验证并处理第5步补采暴露的问题；第7步未结案，新基线、SFT、GRPO及test未启动。

本次教师为GLM，不是原始4B基线。不能把本次两个失败当作4B新成绩，也不能将新发现的软件缺陷倒推为旧基线已经证实的直接原因。

## 实际执行与来源

用户实际批准 `request_user_input_async/call_99b9f8ec7c5f4183bb1e57711ebe9f8a/question0`，答复“批准这个新的固定补采范围”。执行版本c3bb5cc，工作区`AssetOpsBench-execution-gates-revision-20261117`。仅原三项训练场景各一次新尝试，显式关联旧失败及中断；教师glm-5.3／4096／low、专家glm-5.3-flash／16384／max、输入字节上限128000，其余任务与输出Token预算不变。批准不含外部独立审阅、新基线或训练。

|任务|原程序结果／本次处置|请求|tokens|最大输入字节|
|---|---|---:|---:|---:|
|normal_diagnostic_01|完整失败，NoProgress；保留|49|831373|93149|
|normal_diagnostic_02|完整失败，NoProgress；已证实软件误拦，原结果保留|18|273236|90706|
|normal_diagnostic_03|未启动；不在旧grant下继续|0|0|—|

两项均没有输出length、输入字节阻断或任务Token耗尽，均实际完成停机与检查；没有完成处置、恢复核验和工单闭环。第二项没有创建工单。整轮三项未完成，不能报告完整三项成功率。

实际工件：

- [执行包](../../artifacts/industrial/normal_primary_20261117/teacher3_expert_report_capacity_v1/plan.json)，SHA `f1ea4f41fec7c45a0f05a5da5497bee4cfe08154eda5830db1867e09ced6f29b`。
- [来源与逐请求用量核验](../../artifacts/industrial/normal_primary_20261117/teacher3_expert_report_capacity_v1/source_audit_v1/report.json)：原始输入、当前／历史呈现、动作、回执、实际设备、API收据与账本67项唯一reservation匹配，两个14文件检查点与终态SQLite一致；261冻结来源一致。没有程序通过的审阅候选。
- [质量暂停](../../artifacts/industrial/normal_primary_20261117/teacher3_expert_report_capacity_v1/QUALITY_PAUSE.json)原文保留；结算后新增`STOP_REQUESTED.json`封存，明确不是用户中断。`started.json`保留，禁止重开。

## 两个已确认的软件问题及最小修复

修改仅在独立工作区`/opt/data/private/AssetOpsBench-proposal-wording-revision-20261117`，父提交c3bb5cc。原执行工作区冻结源不改。

1. **业务流转提案被误认作专家授予批准。** 首项state120的真实指令是“请仅提出下一项具体方案：approve_workorder 将该工单批准为 APPR……”。旧文字护栏只识别“将工单批准为”，未识别“将该工单批准为”，遂错误拒绝合法提案。修复限定于显式业务动作名及提案语境，接受将／把、该／此／当前的有限同义写法。单独的用户／协调者批准请求、真正执行指令仍拒绝，提案模式工具集中仍无执行工具；没有授予任何批准。
2. **上一执行委托的访问次数阻断新的合法提案委托。** 第二项state125明确提出下一项`read_or_propose`，依据公开目标建议后续具体方案。此前`execute_control_plan`委托已返回。旧LoopGuard仅用`expert:workorder`及世界状态计算指纹，遗漏规范委托意图；在新委托第一次模型生成前便因旧计数为3而拒绝。使用state128原始RUNNING快照、原设备公开视图及内存数据库副本，精确复现了同一旧指纹及拒绝。

LoopGuard修复仅纳入验证后的三个规范意图，计数上限仍为3。世界状态、证据、审批、提案绑定等既有判据保留；不将自由指令、随机subtask ID或改写文字当作进展。相同意图的重复请求、恢复后重复及两种意图之间来回切换仍会被原计数阻止。此改动只适用将来新轮，不迁移或重启已经暂停的执行包。

[实际来源重放](../../artifacts/industrial/normal_primary_20261117/teacher_failure_repairs_v1/report.json)同时证明：旧软件拒绝、修订后合法提案可到生成门禁、没有设备执行、新旧已耗尽计数仍拒绝。没有修改原始结果、评分或失败标签；在分析中单独标注第二项受到软件缺陷影响，不能称其纯模型策略失败。

## 验证结果及未证明部分

- 143项相关离线回归通过，包括业务文字正反例、真实Runtime绑定传递、改写不能重置计数、重启／振荡防护、精确批准与意图工具收窄、来源版本及原正常流程；[JUnit](../../artifacts/industrial/normal_primary_20261117/teacher_failure_repairs_v1/regression.xml)。不是全仓回归。
- 在新源上重做与变更相关的训练侧验证：三个原训练场景及一个合法替代处置顺序，实际NormalRuntime专家循环、native schemas、CouchDB、网关、精确批准、反馈与完工共4条脚本闭环通过；[完整报告](../../artifacts/industrial/normal_primary_20261117/teacher_failure_repairs_v1/complete_scripted_validation/report.json)。复用有SHA的旧检索原文，0模型／外部调用，最大请求81849字节。是脚本可达性，不是教师示范或模型能力改善。
- 新旧261／225冻结来源、原dev42／base9／修订base9及旧补采STOP与数据SHA再次核验。归档1449条／训练视图1198条／169episode不变，两个数据SHA分别为`584c3cd7b684a66b5fa656483186efdbe5fc688e1093d616ab126940c336c339`、`74254a8fdca0e5d5826a17d8a6d644366341e0a84a71c602db39678331126189`。没有合格增量就不创建虚假的新训练版；旧模板、mask、长度及加载恢复证据继续适用于原文件。
- [检查回执取证路线](../../artifacts/industrial/normal_primary_20261117/teacher_failure_repairs_v1/receipt_route.json)已用首项保存的真实检查回执在内存库核验：监测／知识已有`sim_get_operation`，工单没有；旧状态证据被正确拒绝，取得真实检查回执形成的`e_...`证据可支持匹配的已检查根因。不放宽证据护栏，不新增执行工具，不能将修正后的局部片段入库；模型是否能主动选对路线仍未证明。

复现命令（在修复工作区，用industrial-app Python）：

```sh
python scripts/industrial/audit_teacher_failure_repairs_20261117.py --out /tmp/fresh_failure_replay
python -m pytest -q tests/industrial/test_business_approval_wording_20261117.py tests/industrial/test_delegation_progress_20261117.py tests/industrial/test_workorder_delegation_semantics.py tests/industrial/test_workorder_single_variant.py tests/industrial/test_next_workorder_transition_20261114.py tests/industrial/test_normal_primary_20261117.py tests/industrial/test_execution_gate_revision_20261117.py tests/industrial/test_api_efficiency.py tests/industrial/test_v21_dependency_progress_20261114.py
python scripts/industrial/check_normal_expert_capacity_20261117.py --out /tmp/fresh_scripted_complete
```

## 基线原因归因与剩余工作

|原因／问题|已确认作用及证据边界|当前处置|
|---|---|---|
|重复检索、起草误绑执行ID、要求专家批准|旧修订基线的直接来源；两项均未进入批准／执行阶段|实际当前状态与历史报告已分开；合同／动作编码108次诊断未证明策略改善，不直接采纳；仍需完整教师示范与同协议SFT对照|
|旧监测摘要称“未检索”或“待批准”与较新事实冲突|真实输入缺陷；前者在旧基线失败状态存在，后者在训练场景存在，不能混作相同直接原因|协调者和实际专家路径均已修复并无损保留旧来源；本批仍失败，未证明修复提高了模型成功率|
|文字护栏误报及委托切换误判无进展|本批真实指令／精确检查点复现的软件问题；不能倒推为旧4B失败的直接原因|本次两处最小修复及143回归／4脚本闭环；模型效果尚未验证|
|操作ID、证据ID和已读原文混淆|首项把`op_...`交给`read_evidence`；另用旧状态证据支持已检查根因，或引用本次委托未读原文而被正确拒绝|保留真实来源要求，不把正确护栏算违规；既有监测／知识的`sim_get_operation`取证路线已核验有效。工单没有该工具，后续通用接口说明／示范应明确跨角色返回真实证据，不能要求其调用不可用工具|
|复杂条件化未来计划的文字歧义|首项state51的“按回执执行……”与“只提案不执行”共存；改写可过文字护栏，但不足以证明原计划能由固定控制schema表达|尚未解决；不扩大本次业务词修复，不把这一拒绝简单归因4B或已完全修复|
|Token／输入预算|旧8192教师有过截断；16384修订基线两项及本批两项均无此证据。当前各项远低于任务128万tokens|不自动提高输出／任务预算；128000字节候选只按新批准使用，不把字节和Token上限混为一谈|
|完整闭环示范不足|本轮0合格增量；数据尚未进入原始基座权重，不能直接解释原始4B得分|第6步保持原1449／1198数据；后续仅完整合格episode经来源核验和独立语义审阅才加入|

下一步先完成剩余接口／指令呈现问题的本地核验，明确新修订作用；必要时准备另一个固定新尝试范围，显式关联本次失败与第三项未执行。当前grant没有批准修改版本重跑、外部独立审阅或基线，不用它重试。工程与输入问题查清后再冻结新主协议；原始4B是否较弱必须如实测量，不以高成功率作为启动条件。不同源／预算／中断／重试分列，SFT对照必须用同协议。

恢复先读[机器检查点](../../artifacts/industrial/normal_primary_20261117/teacher_failure_repairs_v1/checkpoint.json)及实际summary／账本／STOP；不清除任何旧停止记录，不自动启动模型、补采、基线或训练。
