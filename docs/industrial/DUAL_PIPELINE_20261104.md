# 双pipeline实施与对照要求（2026-11-04）

用户最新要求同时完成自实现SFT/多轮GRPO、verl SFT/多轮GRPO两条路线，各自做到P15，再给共同条件下的对照。该要求取代此前只保留verl正式路线的设置。当前两条正式工业SFT、GRPO均未完成，不以容量诊断或scripted模型充当训练。

配置configs/industrial/training_backend.json启用custom和verl。原自实现入口已恢复，仍单独标识custom；原停用保护继续尊重显式禁用配置。Verl原生依赖编译和短诊断继续原任务，不重复启动。

共用指定DeepSeek教师、Qwen专家、官方资料、通过验收的教师JSONL、固定数据分区和宽裕任务预算。每条路线使用自己的模型、optimizer/RNG、运行namespace、日志、费用和P15演示工件；不共享有副作用的业务运行状态。实际H1单3090，训练和模型推理分时安排。

自实现控制器新增--shared-teacher-episodes选项，直接引用已存在的共同采集，不再为第二条路线重新采集同一批教师数据。缺数据或未通过>=100成功episode/全部9组/长度与mask门槛时拒绝开始正式SFT。旧数据库和预算都保留，不reset旧库。

后续自实现入口（共同数据完成、通过质量门槛且GPU已排空其他训练后运行）：
```bash
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python scripts/industrial/continue_pipeline.py \
  --config configs/industrial/continuation_pipeline_v34.json \
  --shared-teacher-episodes artifacts/industrial/verl_migration_20261104/teacher_collection_v34/episodes/episodes.json \
  --output artifacts/industrial/dual_pipeline_20261104/custom
```

Verl SFT使用scripts/industrial/run_verl_sft.py调用官方训练器；GRPO使用公开AgentLoop接口和官方优化算法，实际训练启动、恢复与评测仍须分别验收。当前代码不能记录为已有完整端到端Verl正式训练控制器。

每条路线都须真实SFT更新/保存恢复、同协议base/SFT dev对照及问题诊断、真实on-policy多轮GRPO和旧logp核对/参数更新、固定test、P14消融与分组统计、P15五类仿真演示/模型数据卡/复现和回滚。原自实现控制器只自动覆盖其配置列出的子集，不以其configured_pipeline_complete替代全部P14/P15交付。

公平性待办：当前自实现逐决策独立context，Verl原生连续context；训练优势/损失归一、tokenizer和算子版本也必须显式核对。统一保留集评测条件，训练协议差异单列或做控制消融。在对齐前只能称整条实现路线对照，不称纯框架因果收益。训练3个随机种子与评测重复次数分别报告；失败、超长、无提升和成本全部留在报告里。

本次验证：3项路线选择测试通过；四个原自实现入口--help恢复成功；compileall及git diff --check通过。底层172项回归/3跳过、Verl4项适配契约及脚本协调+真实Qwen专家的只读桥接诊断，沿用上一个检查点，不当作正式训练。
