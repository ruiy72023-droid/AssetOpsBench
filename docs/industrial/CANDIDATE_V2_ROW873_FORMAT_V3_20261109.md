# 873 格式修订与有界审阅准备

## 2026-11-09：873 多余字段来源及格式 v3 离线方案

- 已核对原始请求和响应：接口参数包含 `response_format={"type":"json_object"}`，系统提示嵌入的 JSON Schema 也包含 `type` 元数据；模型在业务 JSON 顶层输出 `type=json_object`。它们构成可验证的混淆来源，但无法确定模型究竟复制了哪一处。原响应和 ValidationError 熔断保留，不修补成通过。
- 新格式版本 `industrial_delegate_focus_format_v3` 仅澄清输出必须恰有七个业务字段、接口参数和 Schema 不是业务字段；仍使用原有严格校验，不接纳额外字段，不改变业务判断、证据、模型或推理。14 项离线测试通过，覆盖已有合成条件、原响应仍拒绝、额外或冲突字段、错误条件、虚构或未展开引用与缺证据。无 API 调用。
- 生成不可执行、尚未授权的固定方案：先串行 3 条合成校准（正例、反例、未展开证据），全部通过且结算正常并独立核验后，才可另行进入 873 一次真实审阅。合成输入 4829/4815/4827 字节，真实样本 72257 字节；仅该真实样本拟用 80000 字节例外，普通上限 64000、每次输出 8192，首错停止、禁止自动重试。固定方案预留上界 0.435600 元，既有累计上界 2.570960 元，总上限 10 元；这些均非平台实付账单。
- 下次执行之前必须保留历史账本、按现有控制机制核对和处置原 ValidationError 熔断，给新提示实现精确范围和授权的程序防护并做 mock 回归，重新核验共享账本与预算；离线测试不证明真实模型遵循新格式。候选仍未验收，27 条不需因本次格式修订全部重审。
- 工件：`artifacts/industrial/candidate_v2_row873_format_v3_20261109/offline_findings.json`、`offline_plan.json`；脚本 `scripts/industrial/prepare_row873_format_v3_offline.py`；测试 `tests/industrial/test_judge_delegate_format_v3.py`。

