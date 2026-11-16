> 历史启动文件，已被NEXT_CHAT_PROMPT_20261106.md及/opt/data/private/工业多Agent项目_新终端交接说明_20261106.md取代。下面的旧预算、备份、评分器和训练状态禁止直接作为当前指令执行。

请从现有进度继续实施工业多Agent项目，完成custom与Verl两条正式SFT＋GRPO pipeline，各自推进到P15并给出共同条件下的对照。不要只交付计划，也不要每个常规步骤重复请求确认。

工作区：/opt/data/private
实现仓库：/opt/data/private/AssetOpsBench
执行手册：/opt/data/private/工业多Agent项目_手册与架构图/工业多Agent项目_可行性与Codex执行手册.md

先读取适用AGENTS.md、仓库docs/PROGRESS.md最上方记录，完整阅读执行手册及第23节，核对同目录配置示例和架构图。手册是规格，代码、图或脚本存在不代表已经验收；最新状态以真实工件为准。保护已有修改，industrial_llama_rag_project只读，不恢复或修改其任务、环境和数据库。

一、先核对环境，缺失才恢复
三个已迁移并验收的持久Conda环境位于：
/opt/data/private/miniconda3/envs/industrial-app
/opt/data/private/miniconda3/envs/industrial-train
/opt/data/private/miniconda3/envs/industrial-verl
兼容路径/opt/industrial-envs/env-*已经链接到它们。激活和恢复说明见docs/industrial/PERSISTENT_ENVIRONMENTS.md。

最新完整备份指针：/opt/data/private/industrial-persistent/latest_backup.json
截至2026-11-05，指向backups/20261105_162807，verified=true；数据库备份和环境交接均已结束。先核实是否仍为当前有效保存点，不相信旧PID仍有效。

若是新容器，且本地服务/数据确实缺失，执行：
/opt/data/private/miniconda3/envs/industrial-app/bin/python /opt/data/private/AssetOpsBench/scripts/industrial/bootstrap_persistent.py --start-service --restore-latest

已有服务/数据库时核对并复用，不覆盖、不重新init/reset。必要时从持久source_bundle恢复对应冻结源码，校验SHA。不要重装三个环境、重编译已验收FA或重新下载已校验权重。实测GPU/驱动/内存区分H1/H2，上次为单RTX3090；GPU任务分时调度。

private是NFS：静态环境、模型、RAG和校验备份持久保存；实时SQLite/CouchDB继续本地运行，不绕过锁/fsync检查。旧批次、旧失败和预算不能清零。不要全盘递归扫描无关用户数据/模型缓存。

二、当前真实进度，不要重复采集
新版共享教师数据：artifacts/industrial/shared_teacher_v4_20261105/
- episodes/summary.json：126例，122通过、4未通过，其中2例为评分器KeyError；全部9个train组均有合格样本。
- sft_data/data_card.json：accepted_for_sft；导出1354条协调决策。
- sft_data/train.jsonl SHA256：42985cf57f680b6542d57fd890aa28d7a2ccf2bff35905445ffae9db049ea41b。
这是数量/覆盖硬门槛通过，尚不等于语义、引用、真实长度及正式训练全部验收。

数据集data/industrial/benchmark_v4，冻结记录release_v4.json；修复归档与证据见artifacts/industrial/recovery_repairs_20261105/。三类在线pilot与原始数据库复核均通过。v4已修正自动审批冲突、提议ID、过期提议恢复、摘要反馈及输出截断识别；不要撤销这些修复或热改冻结源。旧v3_4为99/126通过且缺组，仅保留对照，不能混入新版正例。

Verl原生依赖/FlashAttention已验收，官方合成SFT短诊断2步并恢复到4步已运行。旧custom32K容量探测也有证据，但均不是正式工业训练，且不能代表Verl的32K容量。两条正式工业SFT/GRPO和完整P14/P15尚未完成。

三、现在按依赖立即开展
1. 收尾P10：修复src/industrial_agent/benchmark.py中entry['arguments']['action']缺失导致的评分异常，补有意义的回归；用原始CouchDB、SQLite和trace独立重核2例。保留非法提议计数及原始冻结结果，另存验证器版本和新结果，不直接覆盖旧数据卡或把异常改判为成功。分析另外2例失败，区分程序缺陷和模型失败；不要求126例全成功。
2. 对v4的122个合格episode及1354条决策审计：引用与证据、动作标签、去重、隐藏字段、train/dev/test隔离；Judge仅作离线语义辅助，不能代替业务终态验证。只在审计证明确有必要时版本化重导出或补采，不默认重采全批。
3. 修正有效配置来源：configs/industrial/dual_pipeline_comparison.json目前仍指旧v3/v3_4共享数据，必须核对并改为本次验收版本；保留旧配置/结果及迁移记录，两路线使用相同合格JSONL字节。
4. 收尾P11及训练前闸门：使用真实tokenizer测量v4输入和动作长度，验证两路线实际上下文容量、本地基线、动作/观察掩码、保存恢复及共同评测协议。禁止静默截断，不能只提高配置值就宣称容量通过。旧容量与短诊断证据能复用的先核对，不重复无意义初始化。
5. 闸门通过后，单卡分时完成两路线正式SFT、dev评估与选择，再分别运行自实现多轮GRPO和Verl原生多轮GRPO。真实环境重新采样，核对组内独立性、动作token掩码、旧策略logp、实际参数更新和恢复。不得用旧教师轨迹冒充当前策略样本，也不得用自研训练循环冒充Verl原生流程。
6. 按手册完成P14消融、冻结测试、分组统计和成本记录，以及两套P15演示、复现和回滚。采样上下文、精度、LoRA及loss归一化等差异必须对齐或单独消融，不把混杂差异归为纯框架效果。现有控制器仅覆盖部分流程，需要补齐真实阶段衔接，不把configured_pipeline_complete当作整个P15完成。

四、持续约束
原型/专家Qwen3.8-Flash，教师DeepSeek-V4-Pro-0813，Judge GLM-5.3；当前本地基座Qwen3-1.7B，固定revision见配置。使用现有私有凭据，不打印密钥、不静默换模型。API预算已授权充足，采用generous配置并记录用量，不另加隐蔽小额限制或反复询问额度。

官方32条资料的用户核对已结项，忠实保留单位、泵号、组件名及大小写，不把缺外部专家重新列为阻塞。训练轨迹的引用质量仍需审计。当前是rule_chiller_v1程序仿真，新增维修和外部物理仿真器尚未实现，不冒称真实现场效果，也不在本轮冻结实验中途混入新环境。

简要说明实际恢复状态、最靠前的未通过闸门后立即工作；阻塞时记录具体原因，继续无依赖工作。持续维护docs/PROGRESS.md，记录真实命令、环境、修改、验证、工件、阻塞和下一步。结束前保存可供下次恢复的进度及必要数据库/训练检查点。
