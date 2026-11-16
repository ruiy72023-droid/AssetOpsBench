> 后续接入已按用户确认切企业Coding Plan，以下标准Key/端点/估价作为历史保留。当前说明见 [企业端点迁移](ENTERPRISE_CODING_ENDPOINT_20261108.md)，验证继续停止。

> 实际结果：用户授权最多3次后，仅第1次glm-5.3-flash收到HTTP429即停；教师/Judge未调用。随后用户明确中止验证，所有剩余请求禁止自动恢复。该次usage在保留工件中未知，3746预留保留，不按零费用结算。下面为此前准备记录。

# Key写入后的首轮接入验证（2026-11-08）

Key文件已仅凭元数据确认非空、0600；没有展示或把真实Key写进日志/测试。普通paid仍false，总输出型号名单/用途校准仍空。写Key不是批准付费，此轮先实现并验证独立有限入口，联网需要单独明确授权。

## 实际实现

`scripts/industrial/contract_probe.py`提供prepare和execute；`src/industrial_agent/contract_probe.py`生成固定请求、验证单独授权、执行和落盘观测。默认prepare只读配置/源码，完全不读Key、不联网。

固定方案位于`artifacts/industrial/api_contract_bootstrap_20261108/fixed_probe/plan.json`，授权模板同目录`authorization.json`默认approved=false。源码内部脱敏修正后重新冻结的plan SHA为57a732a382cff038cdebd4e3fb02a0d726dcb2a395c98992cf35df9b65d3eb94；旧未执行准备保留为fixed_probe_superseded_v1，均没有自动批准。

- 顺序：glm-5.3-flash、glm-5.3、glm-5.2，各最多1次；每次max_tokens2048，thinking enabled、reasoning_effort max，原生auto工具选择。
- 仅要求调用无外部效果的synthetic_echo(value=7)。不执行业务工具，不产生训练数据/教师轨迹或专家结论。
- 三次完整报文分别预留1698/1692/1692字节，各加2048输出，共11226单位；请求输出合计最多6144 tokens。预算单位不是人民币。
- 按[官方价格表](https://docs.bigmodel.cn/cn/guide/start/pricing)的非缓存输入/输出单价估算0.148853元；这是按字节预留与请求输出上限估算，非账号账单或人民币硬限额。首次平台违约仍可能超出请求输出，程序拒收和熔断避免继续扩大损失。
- execute要求批准记录非空、24小时模板有效期、精确plan/源码/API profile/预算/控制文件SHA一致；最多3次或收紧至仅首个专家型号1次。不会自动填写批准字段。额度不得扩过已审查方案。
- 使用现有本地SQLite账本、现batch、全局单在途、未知用量/现存未结算保护及持久预留/结算收据；独立计划次数/预留额度在同一事务校验。不会清账、换batch绕过、抢占现有任务包，或在重启后重放已尝试请求。
- 首个HTTP/响应/身份/usage/总输出/native schema异常停止，结算已报告真实用量，未知用量保留；无HTTP重试、无加额、无换模型/端点、无关闭推理。客户端拒绝跳转，不使用环境代理。
- 200响应先持久保留脱敏原始字段和原响应SHA，再检查；错误不记录可能回显Key的正文。普通调用开关、总输出白名单和用途accepted不更新。

普通Provider仍经过原付费、总输出验证、用途校准和任务包准入。这个例外仅用于批准的固定合成请求，不允许任意提示/工具绕过普通业务闸门。

## 验证边界

本地MockTransport测试覆盖未批准/过期/改payload或源码/扩大授权、单次批准不能调用其他型号、串行共享额度、未知费用、首次异常停止、重启去重、Key意外回显脱敏、保留现有业务任务包、所有普通闸门不被打开。

最终持久app解释器全量回归252 passed、4 skipped（33.65s）；0真实付费请求。此前专项64项包含于全量，不能相加。授权问题已发出但尚未收到预算选择，模板approved仍false。

即使三次都成功，也只得到smoke_observation；不据此写入total_output_limit_validated_models或generation_calibrations。单个微小工具请求不足以证明服务端所有边界、长证据与九用途额度充足。下一关仍需基于明确额度的进一步契约与用途/任务包校准，然后候选语义验收/共同协议冻结及正式训练。

官方参考：[API入口与标准Key分类](https://docs.bigmodel.cn/cn/api/introduction)、[对话补全](https://docs.bigmodel.cn/api-reference/模型-api/对话补全)、[GLM-5.3推理设置](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3)。文档支持字段和端点，不替代账号/总推理输出实际验收。

当前执行状态以同目录authorization与观测收据、PROGRESS最新记录为准；本说明的准备完成不等于联网已发生。
