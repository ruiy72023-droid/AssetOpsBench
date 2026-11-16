# 2026-11-09 Verl 单路线接续决议

用户本轮决定覆盖旧手册第 4.2/23 节的双路线要求：后续只推进 Verl，保持 Qwen3-1.7B。custom 源码、持久环境、历史容量/结果和原始来源保留，不启动正式 custom 训练，不制造尚未运行的比较。旧 dual_pipeline_comparison.json 是历史协议，当前入口为 configs/industrial/verl_active_experiment.json；training_backend.json 已切为 Verl，旧配置副本在本轮工件目录。

现场 preflight：两个 24576 MiB RTX3090 均可见，启动前均空闲；容器 cgroup 配额是 64 GiB/32 核，不能用宿主机 376 GiB 当作可用配额。private 是 NFS4，本地 overlay 启动前可用 334 GiB。CouchDB 3.5.0 可达，三个持久环境标记通过，没有已有项目采集/训练进程。没有 init/reset、安装、下载、付费请求或复用旧 PID。

## 数据接受与历史边界

新 data_card.json 接受精确 SHA f2204fb48499250980cea6bd3d9b0d67a4fa0791da8a5826714c7112a2e0e0da 的 1257 行，122 episodes/9 train 组。不是 training_acceptance。原 1354 行、上一 1258 行、候选 v2 历史卡/审计/抽样 pending 字段均保留；新决议通过独立卡和冻结 manifest 补充，不改写历史。

冻结语义规则 SHA 7bc9b46efb5a04ea18f6e6dd6e647804aba8dce9f9db29f5f3f32322f2d97234 复验通过，24 个证据项无变化。27 条没有重新付费审阅；24 条按原协议复用，22/24/50 仅按三个精确样本的历史报告＋本地源证据例外，不声称有已核验的旧单次原始响应或财务结算。不能从抽样推断全部标签正确。93 确认问题、3 历史未定、原候选行 803 未定继续排除，803 不断言必错。

重新实际运行 audit_teacher_data.py：1257 行通过，split 无交叉、无精确重复、隐藏字段与来源检查无问题，4884 个紧凑证据实例回查通过，22 个原始手册版本可核验。重新实际运行官方 MultiTurnSFTDataset 对全部 1257 行的模板与动作 mask 审计：最长 43755 Token，prompt 无损失，动作含 EOS/换行受监督，49K 内无截断；记录 official_data_audit.json。

## 本轮实际 GPU 与恢复验证

持久 Verl 环境实际生成：48128 输入＋1024 输出＝49152，合成前缀、强制完整输出，仅物理容量诊断，不是任务结果。peak allocated 11559331840 bytes、reserved 13258194944 bytes；细节见 inference_49152_actual_1024.json。

发现固定官方 SFT loader 的 drop_last=True 会在 batch=2 时丢弃 1257 行的尾样本。新增单 rank 数据适配：保持官方 trainer/loss/optimizer/checkpoint，实现不丢尾批。StatefulDataLoader 覆盖和临近尾批恢复测试通过。官方真实 GPU 诊断采用三个合成样本，更新批次 2、1（80、40 Token）；另一个新进程从 step 1 恢复仅执行 step 2。原始检查点序列化字节不一致，独立比较实际模型 703 张量和优化器 1176 张量全部一致；原始哈希差异与张量一致分别记录，不能混为逐字节相同。该短诊断仅补充新尾批适配，不代替历史 49K 20→21，也不冒充正式 SFT。

恢复完成的 checkpoint 导出到静态 NFS 副本必须读回全文件 SHA 并出现 complete.json 才视为可用。本地活动路径保持 /opt/industrial-training。异常写入事件及首次校验程序错误见 verification_attempt_notes.json，原始失败日志保留。

## 实验规格与未过闸门

SFT：原生 Verl d62da4950573d7a4b7ef2362337952e7ab59e78d；兼容 v3 fused SFT；49K/YaRN，BF16 运算、FP32 base/master、LoRA rank8/alpha16/all-linear、lr1e-4、batch2/micro1、2 epochs、不丢尾样本、单 rank。每 epoch 保存，最多保留三个完整检查点，预计两轮 1258 更新，独立训练 seeds 73/74/75 分时执行，CLI 显式传 --seed。不得用诊断检查点当作初始正式 SFT 权重。

固定 dev 为原 benchmark_v4 的全部 42 task/3 语义组；选择各完整 epoch checkpoint，以严格合规成功率、较少非法提议、较少总 Token、较早 checkpoint 依次打破平局。原有 0/42 是旧专家/旧预算的历史负结果，不能当新协议基线。test 42 task 在 dev 选择和全部方法固定后运行，按任务组配对统计；只有三个 test 语义组，置信区间和归因限制必须明确。P14 保留原生可比子集、单/多 Agent、unknown、依赖、RAG、奖励和 base/SFT/GRPO；不再做未运行的 custom 正式对照或切 8B。五类 P15 仿真演示仍需实际结果。

GRPO：真实 API 专家＋原生 AgentLoop、多轮累计上下文、G4、beta0；精确采样 Token/old logp、动作 mask、组内策略固定、独立环境、实际更新/恢复均需实证。协调输出原硬编码 1024 已改为读取 controlled 的 512，防止与运行预算不一致。正式原生 GRPO launcher/数值配置、49K 累计 rollout 能力和真实 old-logprob 重算仍未完成验收，不称已就绪。

程序检查冻结源码/数据/协议 SHA，custom 正式入口被当前 backend 禁用，SFT/GRPO 分别要求真实阶段验收文件；本轮不创建 sft_acceptance.json/grpo_acceptance.json 或伪造 training_acceptance。

当前最前未过闸门：当前 API/controlled 整任务预算校准与同协议未训练 base dev。九用途均未 ready，普通 paid=false。DeepSeek 本地上界 2.782259 元、10 元项目额度剩余 7.217741 元，非平台实付；85 共享预留、77 现金记录、历史熔断及迁移链保留，现金 usage 未知为 0，收据对照无不符。glm-5.3/flash 订阅积分无限不代表超额现金风险消失，所有限额/共享预留/熔断入口保留。

bounded_api_evaluation_proposal.json 是不可执行的离线提案：先仅三个专家用途 probe，最大各 64000 输入字节/2048 输出、串行、首错停、不重试；随后整任务校准另需精确请求、授权和完整预留。42 dev 每策略上界 1680 API 调用/5040000 任务 Token，不能把现有共享额度或 DeepSeek 余额说成已覆盖，也不自动恢复旧全量 Judge。用户的普通付费暂停继续有效。

## 可恢复入口

先运行只读 preflight、verify_v2_semantic_policy.py，再由 industrial_agent.training.experiment.load_experiment 验证当前 pointer。以当前 manifest/data_card 和本记录接续，不运行旧控制器自动双路线采集。正式启动需 sft 阶段真实验收；现阶段运行 require_stage('sft') 应明确拒绝缺少实证。API 条件满足前保留该拒绝，不能改布尔值绕过。
