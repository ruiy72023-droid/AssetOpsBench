# 当前闭环来源与更丰富仿真候选核查（2026-11-04）

本记录是代码与公开上游资料核查，不是安装/编译/接入验收，不改变当前冻结实验或训练规划。

## 当前来源边界

- 原生PlanExecuteRunner和IoT/FMSR/WO MCP实际用于P00/P01工具验证及3个原生基础任务；不是当前四角色Runtime的协调主循环。
- 当前Runtime保留原生failure_mode样例库的直接只读查询。沿用Maximo式工单字段/状态表达及CouchDB业务存储路径，但当前写操作由新增CouchWorkorders+Gateway实现，不是直接调用原生WO写函数。
- 当前监测依赖新增rule_chiller_v1；说明书RAG、任务持久状态/审批/证据依赖、路线A恢复、终态验证、210episode任务及双训练路线是项目扩展。
- 教师采集是DeepSeek-V4-Pro-0813实际担任协调者，与固定Qwen3.8-Flash专家及真实持久仿真工具交互；不是直接生成问答。独立成功且动作被接纳的决策才导出正例，失败保留。API基线/功能闭环不能计作本地SFT/GRPO或现场有效性验收。

## 上游与候选

|候选|公开证据|与本项目关系/待补|
|---|---|---|
|AssetOpsBench官方|https://github.com/IBM/AssetOpsBench ; https://github.com/IBM/AssetOpsBench/issues/339 |当前核查未发现开箱即用、具备本项目冷水机维修闭环的物理仿真器。#339为计划级world-model提案，页面closed as not planned；不能当成已实现后端，也不能据此断言所有分支/社区均不存在仿真。|
|SmartGridBench社区扩展|https://github.com/HPML6998-S26-Team13/hpml-assetopsbench-smart-grid-mcp |变压器维护、合成遥测、MCP/直接调用/编排比较可供研究参考；未据此确认有适配冷水机的物理动态引擎。|
|BOPTEST|https://github.com/ibpsa/project1-boptest ; https://ibpsa.github.io/project1-boptest/testcases/ibpsa/testcases_ibpsa_multizone_office_simple_hydronic/ |HTTP接口含inputs/measurements/advance/results/KPI；该现成case为风冷冷水机，不能直接对应当前水冷冷凝器流量维护场景。读数/控制/推进接口适配较直接，实际点位、故障与维修、恢复序列化及operation防重仍需验收。stop/testid是结束测试，不能当设备停机。|
|EnergyPlus+Sinergym|https://github.com/ugr-sail/sinergym ; https://github.com/NatLabRockies/EnergyPlus/blob/develop/src/EnergyPlus/FaultsManager.cc ; https://bigladdersoftware.com/epx/docs/25-1/input-output-reference/group-operational-faults.html |EnergyPlus有水冷冷水机污垢、供水温度传感器偏移和冷却塔污垢等故障对象；Sinergym封装EnergyPlus为Gymnasium环境，不保证任一默认楼宇都有所需水冷机组及暴露故障/维修动作。需选定模型、故障参数/执行器、维修映射及恢复协议。|
|Modelica Buildings|https://simulationresearch.lbl.gov/modelica/releases/latest/help/Buildings_Fluid_Chillers.html ; https://simulationresearch.lbl.gov/modelica/releases/v13.0.1/help/Buildings_Examples.html |冷水机组件、系统示例及动态能量平衡可复用。需要选定水冷系统、故障模型和可控参数，编译运行或FMU封装、标定。不能称为无需建模的完整维修环境。|
|MOEEBIUS ChillerFaultsSimulation|https://github.com/MOEEBIUS/ChillerFaultsSimulation |已有冷凝侧/蒸发侧流量降低、冷却塔故障等Modelica示例；依赖ThermoCycle和ExternalMedia。未编译，无法声称现代环境兼容或小改即用；故障示例不等于在线维修动作闭环。|

## 建议和实验边界

- 优先对比两种目标：BOPTEST验证动态接口接入；水冷冷凝器维修研究优先考察EnergyPlus水冷机组+故障对象，Modelica作为可定制的备选。这是基于文档的工程判断，尚无本机实测选型结果。
- 接入方案保留四Agent、RAG、工单/审批层，新增独立仿真后端。不能只替换原_observe数字：需映射真实单位、实际可控点、推进/读分离、同ID动作/时间推进防重、快照或确定性重放、故障注入/维修、独立恢复指标。
- 当前0/20/100与80–120均为规则仿真合同；新后端必须定义自己的物理指标和资料适用性，不能直接沿用这些数值或把通用机组命名为Daikin精确数字孪生。
- 新后端要独立数据/协议版本和实验工件，不能热改正在运行的v3_4采集或与旧教师数据无标识混合。现有训练/双pipeline不能因“找到项目”就宣称已接入或质量已验收。
