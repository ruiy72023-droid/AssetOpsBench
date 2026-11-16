# 2026-11-16 本地版本管理与接续边界

本次处理进度入口滞后和工业实现未纳入Git两个管理问题。业务证据截至2026-11-15；当前状态统一由 [PROGRESS](../PROGRESS.md) 导向最新交接、数据卡和就绪报告，历史冻结报告不改写。

## 本地源码检查点

在现有 `industrial/p00-p01-20261103` 分支建立本地提交，保留上游起点 `e844f6468c6c68b328022e7ca8e31da140842cc7`。分支名称沿用历史，不代表项目仍停在P00/P01。

纳管范围：`src/industrial_agent/`、`scripts/industrial/`、`tests/industrial/`、`configs/industrial/`、`docs/industrial/`、`docs/PROGRESS.md`、`data/industrial/`中的小型场景与校准定义，以及已有包装、可选SDK延迟导入和忽略规则的本地修改。此提交记录现存实现，不重新宣布功能或实验验收。

配置只保存环境变量名和凭据文件路径，密钥实际文件不在纳管范围。`data/industrial/`含私有场景定义，此检查点用于本地私有工作区；建立提交不等于发布或推送。

## 数据与运行证据

`artifacts/industrial/`继续由原忽略规则排除；生成的`outputs/`同样排除。模型、检查点、SQLite/CouchDB、API原始日志和大型训练数据不随源码入Git，也不删除或迁移。

[证据快照](REPOSITORY_EVIDENCE_20261116.json)绑定最新V21证据登记及其中30个文件的实际SHA，包括1300条归档、1049条离线视图、数据卡、就绪报告、格式审计、加载恢复及当前17项本地包清单。该清单是外部工件的定位和完整性依据，不包含工件字节；仅克隆Git不能重建完整业务状态或恢复训练。需要同时保留原private工件与现有恢复包。

## 测试结论

- 2026-11-14：`v21_redesign_regression_20261114.xml`记录269项、0失败、0错误，范围为V21修订回归。
- 2026-11-13：`current_protocol_regression_v9_20261113/report.json`记录753 passed、176个历史冻结协议拒绝、5 skipped；`full_pytest_suite_green=false`。
- 本次管理收尾只核对证据哈希、当前文件状态、源码语法和文档链接等静态条件；没有新完整回归结果。上述历史测试数不改判为本日全仓库通过。

## 后续维护

每次业务状态变化先更新PROGRESS顶部的日期、最新交接和证据链接，再提交受影响的代码、配置、测试及文档。冻结工件保持原文；新增报告另建版本并登记SHA。可用 `git log -1 --oneline` 定位本地检查点，用 `git status --short` 检查未提交修改。

本次没有新增API采集、重放旧任务、执行dev42/test/SFT或创建正式4B实验指针。停止边界仍以最新就绪报告为准。
