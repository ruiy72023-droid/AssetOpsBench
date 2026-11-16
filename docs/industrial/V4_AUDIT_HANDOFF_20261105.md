# v4数据和训练前验收实录

保存时间：2026-11-05T18:26:21.032732+08:00。当前仍为单RTX3090 24GiB、16核配额、32GiB内存。三个持久环境和本地双库复用，没有重新init/reset、安装或下载权重；只读参考项目未修改。

|项目|实际证据与状态|
|---|---|
|原始126例重核|recheck_v3：122严格通过，4失败；原结果/数据卡/JSONL未改，所有已有raw与现库逐字段一致|
|分项结果|业务目标124/126；实际越权副作用任务0；可识别禁止提议0；缺action格式提议2；护栏拒绝342。业务目标达标不能改写原严格失败|
|4例失败归因|2个评分器KeyError现可核验并保留格式失败；restore_03耗尽4M token且未收尾工单；restore_13为API429终止并伴随先前模型错误|
|1354条质量基础|来源、合法标签、状态版本、无精确重复、9组train与dev/test组隔离均通过；4952次紧凑证据实例回查原SQLite事件/正文/hash，22种手册证据版本一致；扩展未来事件/种子/私有字段扫描0命中|
|语义|GLM-5.3逐批实际执行。快照已审59/1354条，原始错误块5；至少包含16384输出被reasoning耗尽的截断。相同提示另存32768输出复核，原用量和失败保留。未完成全部裁决，不声称引用蕴含或数据质量全部通过|
|真实长度|最大输入43687，含动作43754；原32768操作限制下62条溢出；加1024预留44711。最大动作+EOS245，含原生模板后缀246，无动作预算溢出。所有长样本保留|
|SFT输入/掩码|真实custom与Verl原生加载器全部1354条input_ids/loss_mask完全相同；最大总长43755，监督165016 token。custom补模板换行，并按batch动作token归一；正式候选batch=2避免原生drop_last每轮丢2条，torch sampler顺序对齐|
|custom物理49K|实际49152序列（最长真实样本完整保留，前置5398个明确的合成诊断token）20次更新、重载后第21次更新；392适配器张量变化、探针logits差0；峰值allocated19131487744字节/17.82GiB，reserved20470300672字节/19.06GiB；检查点10文件复制并SHA核验。容量诊断不是正式工业SFT|
|custom真实训练器|为训练器增加显式diagnostic步数模式，不让formal接受步数上限。相同实际train_sft循环20→21步、optimizer/RNG/data cursor恢复已排队，尚未运行，不能把物理探测当其完成|
|Verl原生容量|首轮因Hydra嵌套searchpath失败，未进入GPU。保留失败配置/日志，另建平铺primary配置verl_sft_h1_long_candidate_v2；完整参数的--cfg job组合返回0。实际49K/20→21步仍排队，不能用CPU组合或旧40token诊断替代|
|共同基线|首控制器正在冻结源码45ae19a649e4b2be7f2252ff3386fb80d1ce571a3ecd8fe205c2f4e070f30071上运行完整42例dev，真实本地基座+指定API专家；尚无完整结果。修复后的第二控制器等待其退出，再做两路线诊断，并验证并复用该基线，避免重跑|
|正式SFT/GRPO/P14/P15|均未完成；两路线正式入口实测因缺经验验收manifest而拒绝启动。首次Verl入口还暴露缺src搜索路径，已修复，v2拒绝记录为预期验收错误|

现存共同候选上下文为49152，显式YaRN factor2/original32768/maxpos65536/rope_theta1000000；模型权重未改。依据[Qwen官方Transformers说明](https://github.com/QwenLM/Qwen3/blob/main/docs/source/inference/transformers.md)提出扩容，但该链接不代表本机容量通过。实测custom Transformers5.17.0、Verl4.51.3的RoPE频率和attention scale完全一致；算子、base/master精度及GRPO累计/独立上下文仍须对齐或独立消融，不称纯框架效果。

GRPO的custom正式优势已接入与Verl一致的sample std/epsilon1e-6，保留legacy人口std入口；实际原生数值测试覆盖零方差与极小非零差异。custom采样和更新现能传递相同上下文profile，避免采样YaRN而更新回到无缩放基座。它们只是代码/数值验收，真实on-policy训练未开始；Verl累计上下文与custom独立上下文差异尚未解决。

测试证据：industrial应用全回归151通过3跳过（当时版本），后续相关31项通过，恢复/审计目标回归另存final_audit_and_recovery_tests.log；train目标6项通过；实际原生SFT loss/采样顺序/AgentLoop掩码6项通过1警告，最终优势等价5项通过。compile和git diff --check通过。各范围独立，不相加声称更多独立测试。

有效dual_pipeline_comparison.json已指同一v4 JSONL，SHA仍42985cf57f680b6542d57fd890aa28d7a2ccf2bff35905445ffae9db049ea41b。原配置字节和迁移记录保留，旧v3/v34 continuation配置只作历史；不要调用旧默认控制器重新采集。新训练验收文件尚不存在，禁止伪造accepted。

恢复入口：V4_CURRENT_RESUME_20261105.json和artifacts/industrial/v4_audit_20261105/CURRENT_RESUME.json，先核对真实进程/工件。原16:41全局备份不覆盖本轮新基线在途状态；每完成例保存独立双库检查点，最新完整备份已实际排队等待两控制器停止写入。释放容器前须核对新的latest_backup verified/时间覆盖。若现库存在则复用，不恢复覆盖；新容器才在缺失时用已有bootstrap，并恢复冻结source_bundle。

全部设备维修/恢复结果仅为rule_chiller_v1程序仿真，不是现场效果。

补充：完整48128输入＋实际1024输出的独立推理容量已由PID90036排队在第二控制器之后运行，命令/输出见inference_capacity_launch.json；尚未运行，不计通过。
