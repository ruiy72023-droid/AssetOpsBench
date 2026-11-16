# 873 格式 v3 校准结果

## 2026-11-09：873 格式 v3 真实合成校准停止

- 原 873 ValidationError 响应、用量和结算独立核对，原失败和历史共享熔断保留；以固定计划另设新批次，不清零旧账。固定发送保护与格式回归共 20 项本地测试通过。
- 串行三次合成请求：正例 `acceptable` 通过；反例 `error` 通过；未展开关键证据例期望 `uncertain`，实际 `acceptable`，触发 `ValueError: material evidence unavailable`，首错停止。第三次响应没有重现多余 type 字段，但不能视为缺证据校准通过。
- 用量输入 2495、输出 5004（合计 7499）Token；三次费用上界合计 0.043519 元，累计上界 2.614479 元；平台实付未核验。第三次结算含 ValueError，故全批结算不属于全部正常；账本未知用量为 0，旧账及凭证核验未变。
- 未发送真实 873，未自动重试；语义审阅及候选数据仍未验收。需分析缺证据例为何判断 acceptable，离线修订与测试，制定新的有界校准后才可考虑继续。详见 `artifacts/industrial/candidate_v2_row873_format_v3_20261109/calibration_verified.json` 和 `calibration_stop_analysis.json`。

