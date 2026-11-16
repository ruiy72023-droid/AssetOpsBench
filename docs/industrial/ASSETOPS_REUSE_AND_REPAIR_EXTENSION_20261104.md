# 维修扩展与原生数据复用核查（2026-11-04）

本记录是对用户可行性问题的只读调查。尚未安装外部引擎、新增维修动作或改变冻结教师采集。

## 原生资源与当前使用

现场GET检查industrial_baseline_20261103_*：asset/iot/failure_mode/failure_code/workorder存在；catalog/vibration/model_catalog/feature_catalog/alert/event不存在。数据库doc_count含设计文档，不能直接当业务记录数。初始化器仅加载前五类，因此“仓库带有样例”不能说成“当前业务库已加载并使用”。

本地固定上游样例：资产6条，Chiller6遥测2896条、metro_pump1原文件5116条（资产描述为压缩机/气动系统）、hydraulic_pump1原文件2205条、motor01振动4096条，原工单CSV3条、故障码10条、pump故障模式1文档/2条目。以上为源文件条数，不是独立任务/故障标签/动态维修样本。通用catalog的资产/故障/传感器CSV各1行。model_catalog为1条TinyTimeMixer context96/horizon28元数据，feature_catalog为2条特征/变换元数据；目录存在不证明权重已下载或推理可用，本地artifacts/tsfm_models不存在。alert/event在collections.json有schema但默认manifest未给样例。

当前主闭环直接只读查询failure_mode；资产/遥测/原工单以原生基线验证为主；failure_code已加载但未作为当前仿真报警判据。优先扩展资产/测点映射、多变量遥测、故障分类及当前工单历史/成本等与任务有关数据；振动用于泵/电机专题；TSFM先做独立预测/趋势能力评测。不要以全部数据/工具使用率作为验收目标。

## 可复用外部资源与候选维修

- EnergyPlus故障模型：冷水机/冷凝水供水温度传感器偏移、冷却塔污垢、水冷冷水机污垢等。官方源码https://github.com/NatLabRockies/EnergyPlus/blob/develop/src/EnergyPlus/FaultsManager.cc ；说明https://bigladdersoftware.com/epx/docs/25-1/input-output-reference/group-operational-faults.html 。适合将校准/更换传感器（消除偏移抽象）、清洗冷却塔/换热组件列为候选；修复动作映射、参数在线可变性和独立核验仍待开发实测。
- Modelica Buildings Movers已有泵/风机性能、压头/流量/转速模型：https://simulationresearch.lbl.gov/modelica/releases/latest/help/Buildings_Fluid_Movers.html 。泵性能恢复/更换泵可作参数恢复的设备级抽象，不等于现成拆装维修模型；需选择模型可调参数/重初始化能力并实现独立判据。
- MOEEBIUS冷水机故障示例https://github.com/MOEEBIUS/ChillerFaultsSimulation ：冷凝/蒸发侧流量减少、冷却塔故障等，依赖ThermoCycle/ExternalMedia。未编译，不称现代环境即用。
- 原生AssetOpsBench提供IoT/FMSR/WO/振动/TSFM工具与数据组织，不能仅凭工具或工单文本宣称换密封/压缩机/制冷剂维修已存在。压缩机、制冷剂和密封泄漏等若需物理机理需额外专门模型、参数、资料与验证；本次未确认小改即用方案。

## 建议

先独立扩展版：保持现有版本原样，验证一个动态后端；选择传感器校准、冷却塔清洗、泵性能恢复三类候选。每类须有可观测故障、正确/错误维修区分、动作审批及回执、匹配资料、独立修复指标和未恢复反例。新增工具名字/工单描述不是完成。旧20/100反馈与80–120恢复条件不能直接套用。新版本需要独立场景/数据/奖励验收，不能在原v3_4采集途中热改或混合结果。建议为工程判断，尚非部署排期/验收结论。
