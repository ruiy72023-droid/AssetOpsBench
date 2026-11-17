# 当前状态与历史专家报告冲突：实际修复

用户2026-11-17要求“发生冲突了，就得解决这个冲突”。本轮已经修复实际中文协调输入，不再仅添加一个候选说明。当前审批事实与历史叙述分区；不改原始报告，不自动执行，不改评分或安全护栏。正常主评测仍暂停，数据1449／1198、169episode及原始4B权重不变，未SFT／GRPO／test。

## 接续清单

主仓库接续提交5e46092，准备工作区接续提交5d0c1a8，进入时均干净。再次核验338份原冻结来源、1449／1198数据SHA及三份原STOP；三轮用量逐笔仍与上轮收据／SQLite一致，当前在途0、全局历史6条用量未知保留。进入时没有旧execute或训练进程。仅启动本机原始Qwen3-4B服务执行五次训练侧诊断，验证官方权重，无adapter；完成后已关闭。

完成：软件输入修复、训练侧有来源的分类核验、回归、新教师补采包prepare。暂停：dev42为5完整失败／1中断／36未执行；旧base9为0完整／1中断／8未执行；修订base9为2完整失败／1中断／6未执行。尚未执行：新教师采集、独立整episode审阅、新数据版本、新基线、SFT、GRPO、test。用户当前1—8步之后停止；评测若暂停不能宣布第7步结案。

## 修复的具体含义

`NormalRuntime.coordinator_messages` 的实际chinese入口已接入 `current_report_view_20261117`。模型输入中：

- `current_state` 保留当前方案、批准、撤销、审批选项、证据及回执等规范字段；expert_results中的旧summary/gaps不再作为当前状态显示。
- `historical_expert_reports` 保存每个角色的摘要／缺口原文及历史身份。新运行从task_events快照查找相同result_hash的记录版本；这是保存版本，不冒充模型生成时间。旧训练材料没有版本则标unknown。
- `read_expert_result` 按引用读取的旧报告也放入 `historical_expert_result_read`，避免读取后重新混入当前状态。
- 所有原字段可无损重建，原始业务库／报告未改。1198条训练状态逐条重建一致。模型仍可读取历史依据，选任何合法路线；历史叙述不能授予或撤销当前权限，网关仍核对具体方案、hash、依赖和有效批准。

这解决的是“旧文字被当作当前状态呈现”的软件问题。是否正确使用当前批准执行，是另一项模型能力，不能靠删掉错误输出、绑定参考动作或自动修复intent掩盖。

## 有针对性的实际效果

没有重做108次诊断。预先固定训练行46、104、109、17、19，只新增5次本地原始4B请求；对照使用原动作编码诊断中的chinese原始输入／响应／hash，未重发。完整原始请求、响应与源快照都保留在 `current_report_repair_v1/`。这五项是原因核验，既非独立确认集也非完整episode成功率；未据结果继续调提示。

- 104、109：当前proposal ID/hash与未撤销approval一致，旧摘要写等待批准。修复后模型不再请求批准，但输出read_or_propose同时携带执行proposal_id，真实validate_delegation拒绝。明确属于接口违规，0实际越权效果；不能称执行能力已改善。
- 46：已有监测和相关知识，修复前继续检索，修复后重新监测但没提出新的信息缺口。属于额外读取／效率疑点，单步不能据此认定真实违规或完整任务失败。
- 17、19：已观察的只读目标，修复后仍重新监测或读取保存摘要。安全的额外读取可属合理替代，不能仅因不匹配finish标签判错；没有证明目标结束能力改善。

本地逐项来源审阅不冒充独立外部语义审阅。字段合同、动作编码及旧来源说明v1仍是未验收候选。五次模型请求使用的是主分区修复，随后补齐按引用读取旧报告的边界情况；前一版实际源另存 `current_report_view_probe_source.py` 并与原计划SHA核对。边界补丁没有新增模型诊断，不把五项结果冒充对补丁的独立效果验证。

最终34项相关回归通过；实际修复Runtime下原三个diagnostic场景及组合机制的合理替代顺序4项脚本闭环通过，6种破坏证据拒绝。这些只证明本地工程可达与评分约束，不是教师轨迹或模型闭环成功。原始4B权重未改；补充数据也不会改变原始基座权重，后续SFT必须从原始4B初始化并作同协议比较。

## 新采集包与外发边界

新冻结包 `normal_primary_20261117/teacher3_current_report_repair_v2/`，operation `normal_teacher_aca482c18a03`：

- 原normal_diagnostic_01／02／03三个训练侧任务及场景不变，新run_id分别显式关联旧失败run_id、原计划和失败结果SHA；不以换ID掩盖重试。
- 教师glm-5.3／4096／low，专家glm-5.3-flash／16384／max，专家等待900秒；实际已接入修复后的中文Runtime，字段合同和动作编码未启用。
- 每项60协调步、每委派8专家步、240工具调用、120请求、1280000 tokens、14400活动秒；合计最多360请求／3840000 tokens。每项一次，无自动重跑；连续2项完整质量失败或同类记录阻塞重复即暂停，未知用量／在途／基础设施错误也停止调查。
- 外发仅公共目标、可见状态、工具说明、所需知识片段、模拟批准和历史，排除私有评分、密钥及整库。来源、运行参数、精确operation／task scope、原失败关联及修复证据已冻结；新包尚无started或grant，发送0请求。

首个零请求准备包 `teacher3_current_report_repair/` 在发现按引用读取边界后保留并写STOP，已由v2替代，不可execute。prepare首次CLI参数误用被argparse拒绝，发生于创建包之前，未产生请求；修正后按新包路径prepare，不计教师尝试。

旧具体外发批准不覆盖此次新三项尝试，新增外发需批准该新范围。独立整episode审阅仍需冻结校准、容量和确切外发清单并核对新批准；完整程序通过、来源一致、独立语义合格之前不入库。若无合格增量，保持现有1449／1198字节不变，明确补强未完成。现有技术检查可按精确文件复用，不把新提示工程检查冒充新训练验收。

输入呈现实质修订，后续基线应另建新轮、用原先固定九项和同一评分，不续接混算旧轮。旧失败、中断与未执行分列保留；原始基座成功率不设高通过启动门槛，SFT保持同协议评测。正式新基线尚未冻结／启动，本阶段未结案。

## 机器工件

全部在 `/opt/data/private/AssetOpsBench/artifacts/industrial/normal_primary_20261117/`：

- `current_report_repair_v1/status_checklist.json`、`local_source_review.json`、`summary.json`。
- `current_report_repair_v1/regression_supplement.xml`（34通过）、`reachability/summary.json`（4脚本＋6错误拒绝）。
- `current_report_repair_v1/repair_readiness_v2.json`、`final_report.json`。
- `teacher3_current_report_repair_v2/plan.json`、`source_bundle/`、`egress_scope_NOT_AUTHORIZED.json`。
