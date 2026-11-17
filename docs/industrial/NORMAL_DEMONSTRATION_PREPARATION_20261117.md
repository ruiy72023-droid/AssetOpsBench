# 正常示范补采：本地准备核验（2026-11-17）

本轮仅完成本地核验、输入来源时态候选和后继补采提案。新外发0、新模型调用0、新训练行0、权重更新0；未恢复任何基线，未SFT／GRPO／test。正常主计划第7步仍未结案。工作区 `/opt/data/private/AssetOpsBench-normal-demonstration-prep-20261117`，父提交5609fbf；复用进入时已有的三个未提交准备文件及v1工件，旧文件与旧失败未覆盖。

## 当前证据

- 338份既有冻结来源逐文件SHA一致，dev42、base9、base9_budget_revision的STOP字节不变；开始与结束检查均无旧execute、本地协调服务或训练进程（检查命令自身排除）。
- 按reservation收据的精确operation_id关联原始响应、settled收据及只读SQLite实际用量：teacher3为76请求／1145553 tokens；base9为10／157491；修订base9为31／438552。三轮各自未知0、在途0。全局历史另有6条actual未知、在途0，不能并入这三轮，也不能清零。金额未作平台账单验真。
- v1审计的scoped_ledger实际只按共享batch_id分组，三项均误列全局统计；保留原文，v3明确纠正。234份三轮reserved／settled收据未登记于历史receipt_hashes索引，不能宣称历史索引完整；当前字节已SHA登记，原始响应usage／收据／SQLite逐笔一致，未补写活动账本或伪造历史登记。
- 归档1449条SHA `584c3cd7b684a66b5fa656483186efdbe5fc688e1093d616ab126940c336c339`；训练视图1198条SHA `74254a8fdca0e5d5826a17d8a6d644366341e0a84a71c602db39678331126189`。169 episode和251排除不变。

## 软件／输入与能力问题区分

1198条原训练输入的候选呈现逐条保留原状态和Schema，标签未改。词项扫描发现84条潜在时态冲突，只是筛查，不是84条语义错误。训练行（0起）104、109已具体核对：当前proposal.id/hash与未撤销approval一致，approval_options为already_approved；持久workorder摘要仍称等待批准。这是可复现的文字时态冲突，不能推断批准失效，也不能证明它是协调决策错误的唯一原因。

第17、19行是已观察的只读任务，恢复证据不足不阻止按只读目标结束；第46行的专家资料缺口也涉及不同报告上下文。不同任务目标、旧角色报告和当前规范记录需要区分。先前动作编码在这些状态仍发生重复观察／检索或重新起草，合法率改善不等于能力改善，原标签匹配与评分不改。

新候选 `state_provenance_candidate_v1` 明示当前规范字段和持久报告来源类别；报告生成state_version未知时标为未知，不伪造时间戳。原摘要、当前状态和所有动作完整保留，不推断批准，不选择下一动作。独立ProvenanceRuntime提供可选入口，旧NormalRuntime与旧冻结执行器未改；候选尚未接入新外发执行包，也未验收为基线提示。

## 本地验证与限制

28项针对性测试通过（来源呈现、暂停策略、正常评分、授权门禁）；不是全仓回归。真实Runtime／CouchDB／仿真器／OEM及项目检索下，原三个diagnostic任务及组合机制的替代有效处置顺序共4项脚本参考闭环通过，六种破坏证据全部拒绝。检查在每次协调dispatch时验证候选消息保留当前状态；没有模型选择路线，所以这些不是教师episode或候选决策改善证据。dev任务和test未用于本次候选开发。

首次本地检查错误使用train分组，而实际名称为diagnostic，StopIteration发生于任务初始化之前；失败目录和日志保留，修复入口后另建training_reachability_v2。首次后继审计假定新收据全在旧hash索引，断言失败，空v2目录保留；v3显式披露缺项并交叉核对实际usage。均非模型任务失败，未覆盖任何原成绩。

## 新批次提案与尚缺条件

`demonstration_preparation_v3/batch_proposal.json` 固定原三项任务、公开目标、私有仿真定义和旧失败SHA；新attempt各一次，绝不使用旧run_id执行。教师glm-5.3／4096／low；专家glm-5.3-flash／16384／max／900秒。每项60协调步、每次委派8专家步、240工具调用、120 API请求、1280000 tokens、14400活动秒；三项合计最多360请求／3840000 tokens。连续2项完整质量失败或同类记录阻塞重复即暂停，不补足成功配额、不自动重跑。

独立整episode审阅拟最多3校准＋3轨迹请求，deepseek-flash每次输出16384、总输入输出每次128000、合计768000 tokens，无重试；任何超长或校准不符即暂停。合理替代顺序允许，知识适用性、准确批准、实际效果及完整恢复需独立核对。只有完整程序通过＋来源核验＋独立语义合格才允许追加到新版本，不能剪失败片段。此为预算设计，尚非校准或语义验收。

仍需在新外发之前完成：新执行包接线并冻结精确源码／operation及task scopes；选择并hash三份整episode校准材料（现有单步校准不可冒充整轨迹校准）；验证审阅包容量并冻结确切外发清单；取得对应新范围的明确外发批准。本轮用户只批准本地核验与准备，旧第1—7步及专家预算批准均不能扩成新补采或重跑批准。当前提案刻意没有可执行grant，不启动旧execute。

候选未获得新教师或4B模型改善证据，不能提前冻结主评测为已验收协议。之后仍须训练侧必要验证、完整来源和语义准入、正常协议冻结，再安排新的原始4B基线并如实结案；本轮继续停在SFT之前。

## 机器可读入口

工件根 `/opt/data/private/AssetOpsBench/artifacts/industrial/normal_primary_20261117/`：

- `demonstration_preparation_v3/audit.json` SHA `70987fb9faa874700b1eaf12ca93ddcf9fb0a2f80c35de10db678affe5fb8cab`。
- `demonstration_preparation_v3/batch_proposal.json` SHA `7407fedfc7d2a45e29b993bfacf59fdfceaad5874bea8456b478a66b78095d53`；包含当前源文件hash，尚未授权。
- `demonstration_preparation_v1/local_candidate_tests.xml`：28通过。
- `demonstration_preparation_v1/training_reachability_v2/summary.json`：4脚本闭环＋6种错误拒绝。

后继审计脚本使用只读账本与排他新目录写入；已存在输出禁止重跑覆盖。下一次核验应新建版本并保留本轮快照。
