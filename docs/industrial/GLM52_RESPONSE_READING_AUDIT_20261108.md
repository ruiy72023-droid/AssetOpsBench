# GLM-5.2 响应读取链路专项审计（2026-11-08）

本轮遵照用户限定，只查返回响应的读取、解析、归档与报告，不再排查/修改调用方式，不新增API调用。结论：**没有发现项目将外层5.2误读/覆盖为5.3的证据**；确有摘要字段不清晰和历史原始字节证据不完整的问题，已补充诊断，不能把它们当作旧响应5.3的来源。

## 实际读取路径

1. 官方SDK适配器的httpx响应钩子read原响应体，保存的是本次函数局部captured列表里的原httpx.Response。
2. SDK Completion声明model为Optional[str]，默认None；解析从response.json()构造，没有将请求model或固定5.3写回原HTTP正文的逻辑。
3. SDK适配器返回原httpx.Response，不使用SDK对象的model替代原JSON字段。项目在contract_probe.py用response.json()，读取的是data.get('model')，即HTTP响应JSON最外层。choices/message/content均不作为型号来源；实际调用非流式，无SSE拼接路径。
4. 收据在型号判定前落盘，data字段只做凭据回显脱敏，不对型号做补齐、别名替换或从配置取值。Provider正式路径同样读取r.json()最外层model。summary旧model来自case.body.model，**代表请求型号**，并非实际返回型号；这会使摘要含义模糊，但不会产生原收据中5.3字段。

## 历史工件独立复核

三次Judge真实收据逐一按文件/唯一reservation/请求编号关联，使用标准json和独立pydantic_core解析，并用SDK Completion做离线类型化回放，结果均为5.3；没有把教师5.3响应误配到Judge的迹象。

| 原请求编号 | 保存的HTTP响应外层model | 独立JSON解析 | SDK离线回放 |
| --- | --- | --- | --- |
| 2026110820111212f0e378a1b2487e | glm-5.3 | glm-5.3 | glm-5.3 |
| 20261108210709fd54802e16a04db1 | glm-5.3 | glm-5.3 | glm-5.3 |
| 2026110821253477f0d9d532c647c9 | glm-5.3 | glm-5.3 | glm-5.3 |

同时核验前两轮标准/SDK实际执行源码checkpoint的全部文件SHA与各自inventory匹配。所有旧收据保持原SHA，未重写失败记录或把旧结果转换为通过。

证据限制：历史收据留存的是解析/脱敏后的JSON和原HTTP正文的SHA，没有单独保存原始HTTP字节。因此不能事后对原网络字节重新解码或直接观察上次SDK对象；本轮离线回放不冒充补采的真实返回。上述结论依据已留存工件、当时冻结源码，以及当前离线响应链路测试，不是对后台权重的判断。

## 已补齐的读取诊断

- 新summary明确分别写requested_model、response_model、response_request_id、model_identity_matches；旧model保留兼容并明确其请求含义。
- SDK读取钩子记录解析前的原外层model/正文SHA、SDK对象model/解析异常类别、解析后的正文SHA，明确原正文是否被SDK改动。生产读取仍使用原JSON。
- 新探测收据保存安全条件下的原始正文文本与body字节base64，原始SHA可独立复核；若正文/解析内容回显Key则不保存原文/原字节，诊断字段也脱敏。不会为补证自动再发请求，也不会修改已保存的原始收据。
- 仅补响应读取/报告字段，API端点、SDK版本、型号选择、请求参数、Key、付费暂停及预算未改。

本地测试覆盖：外层5.2/5.3/缺字段、正文自称5.3、choices和message中的假model、同HTTP client连续三响应隔离/钩子清理、SDK类型对象被修改而原JSON不变、历史收据回放、成功与失败摘要型号分别记录、原字节SHA/JSON一致以及凭据回显不入原文日志。

全量316 passed、4 skipped（36.16s）；随后补原字节持久字段和脱敏回显测试，最终针对响应/阶段/探测链路44 passed（6.16s）。所有测试仅MockTransport/本地回放，未读取Key值、未实际调用模型。本轮账本和控制文件SHA前后完全一致：生产仍7请求、15829保守单位，paid=false；旧7492未知占用保留，原数据/候选/训练状态不变。

工件：artifacts/industrial/glm52_response_read_audit_20261108（独立审计、冻结源码校验、旧收据SHA、前后生产状态及测试日志）。下一步仍可持已存在的请求编号向平台核对精确型号与外层model字段规则；不自动续测或放行后续审阅。
