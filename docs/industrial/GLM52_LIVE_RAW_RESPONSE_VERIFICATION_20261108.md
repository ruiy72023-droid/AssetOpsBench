# GLM-5.2 再次真实调用与原始响应验证（2026-11-08）

用户明确授权实际调用一次5.2，再检验返回内容。本轮按此恰好发1条真实请求，不是旧日志回放；沿用现官方ZhipuAiClient0.2.3及标准端点https://open.bigmodel.cn/api/paas/v4/chat/completions。实发model=glm-5.2、thinking enabled/reasoning_effort max、非流式、输出上限2048、温度配置1.0实际SDK0.99，无重试，无其他型号请求，无后续审阅。

## 本次现场结果

HTTP200，正文OK，finish_reason=stop，无截断。
原始HTTP正文JSON最外层model=glm-5.3；SDK解析前原JSON外层model=glm-5.3；官方SDK返回对象model=glm-5.3；SDK返回后再次读取JSON与保存收据model=glm-5.3。标准json与独立pydantic_core对同一本次原字节解析完全一致。

SDK解析前后正文SHA完全相同，收据保存的原字节base64解码后SHA再次一致。原字节另存original_response.json与original_response_body.bin，两份内容完全相同，均非重新序列化JSON；不含Key回显。已用严格证据分级器核对请求体SHA、原字节SHA、重复JSON键、保存JSON、SDK前后及对象字段，无不一致项，结论provider_label_mismatch。

request_id：20261108214246900f2764cb5341e9。
用量：输入26、输出52，其中推理49已包含在输出，合计78 Token。

这次直接取证表明本次收到的响应原文确实声明5.3，而不是项目读取后把5.2改成5.3。仍不把响应声明等同后台权重鉴定；backend_model_verified=false，需要平台侧针对本请求解释resolved model/版本及model标注规则。

## 保全

调用前22项本地回归通过（2.58s），32份执行源码/配置归档SHA读回及SDK源码摘要验证。真实请求仅1次，遇型号不符已停止，单次授权terminal，无重试/换模型/扩输出/后续结构化或审阅，不生成总输出/用途/语义/训练accepted。

旧7条reservation及reserved/settled收据SHA全部保持。现代账本累计8次、15907保守单位，本次增加78实际Token，旧7492未知仍占用；paid=false，总输出名单仍空。无Key、调用配置或预算改动，原数据/候选/训练结果保持。

工件artifacts/industrial/glm52_live_response_verification_20261108，含原始JSON字节、SDK前后对照、严格证据核验、收据、计划/terminal授权、执行源码与旧账保全检查。本次原字节证据补齐，不倒填之前缺原字节的历史记录。
