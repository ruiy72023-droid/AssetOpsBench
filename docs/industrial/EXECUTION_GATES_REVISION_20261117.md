# 执行门禁修复与恢复后核验

接续7f3d52f，独立工作区 `/opt/data/private/AssetOpsBench-execution-gates-revision-20261117`。没有重开旧execute，也没有新增API／模型请求、训练行或权重更新；SFT／GRPO／test未启动。

关机前59请求／885377tokens、未知0／在途0已再次逐笔核验；全局历史6条未知保留。两份各14文件终态checkpoint完整，原225冻结来源及旧STOP和新STOP仍一致。原数据1449／1198、169episode不变。

## 原因与修复

首项真实失败发生在专家subtask 4dbd8c78ac594282a1586ac5b35f5115第5步、state306。消息本身91734字节，工具Schema3291字节，加其他请求字段与1024预留后为96221，超过96000字节门禁221字节。按同一委派最后保存的实际请求模板，替换为失败前保存wire重建；不是一次新API调用。只压紧user／tool中JSON表示空白，得到95631字节，原限额不变。字面原文、嵌套JSON字符串、所有值、assistant原生工具参数和消息顺序保持；现有无损引用编码继续适用，不删除历史或证据。

仅剩369字节余量，不能宣称后续所有请求或完整episode都能容纳。全部已保存委派上下文均已逐个语义往返核验，仍不代表未观测后续请求容量或模型能力改善。后续先做全流程容量设计与训练侧验证，不自动扩限、截断历史或重发任务。

执行器有两个真实接线缺陷：Runtime将SpendingBlocked写入outcome而外层error保持None；旧程序据此把输入门禁阻断和用户STOP当普通质量失败，并在首项工程阻塞后继续第二项。新程序在保存结果和决定下一项前统一读取真实outcome：用户STOP单列interrupted，其他SpendingBlocked列engineering_blocked，均立即停批，不计连续质量失败，不改变原score。已知且已结算的模型输出截断仍保留为质量失败，不能借工程分类排除。

未来字节门禁拒绝将保存完整未发送payload、实际大小及限额，明确request_sent=false、reservation_created=false；发生在凭证读取和账本预留之前。方便精确复现，不冒充已外发请求。

## 验证与边界

63项相关回归通过，覆盖真实Runtime outcome.error_kind=SpendingBlocked、error=None的执行器下一项决策、用户中断、输入门禁、模型输出截断、精确授权、角色等待和无损上下文。两项真实原结果离线回放均立即停批，原成功／失败评分不改。另对全部已保存委派上下文做语义恢复及原生assistant消息保全检查；不是完整仓库回归或完整模型episode验收。

工件根 `artifacts/industrial/normal_primary_20261117/execution_gates_revision_v1/`：`replay_report_v2.json`、`regression_final_v2.xml`、`all_contexts_and_preservation_audit.json`。旧回放报告和补修前源码另存，后继V2登记最终来源SHA。

## 不提高Token上限的依据

修订基线两项完整失败分别198028和173086任务tokens，任务上限1280000；专家31响应与本地18响应均无length。二者因NoProgress停止，只有5次协调输出，不是Token耗尽。新教师首项是输入字节门禁，不能混称Token上限；程序还另有单响应输出上限、单输入字节上限、整任务用量上限，三者分别核对。提高Token上限不能修复重复检索、动作合同混淆或旧摘要时态问题。

旧三项新教师范围已started／STOP，首项工程阻塞、第二项用户中断、第三项未执行，无完整合格增量。不能继续旧execute或把旧具体批准迁移到新版本重跑。本次“继续”支持本地修复与准备；任何新的具体外发先冻结新包并核对授权。第7步尚未结案，完整任务容量和新的完整教师示范仍待补齐；不启动SFT。
