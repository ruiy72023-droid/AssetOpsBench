# GLM-5.2 官方 Python SDK 接入与单次验证（2026-11-08）

用户要求：GLM-5.2改用官方Python方式并快速实测，其他调用方法不变。官方依据：https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2 。

## 方法对照与实际改动

原方法为httpx直接发送JSON/Bearer，地址已为标准端点；现使用官方 `from zai import ZhipuAiClient` 与 `client.chat.completions.create(...)`。默认端点与原标准地址一致；显式固定base_url防止ZAI_BASE_URL环境覆盖，不切到海外ZaiClient。GLM-5.2的thinking enabled/reasoning_effort max不变。温度按用户给出的官方示例设1.0，SDK 0.2.3会实际改写为0.99，已在计划与wire中记录。示例65536不是当前微小验证所需，仍限制2048；此额度不代表真实审阅已足够，不开启流式，不重跑博客生成任务。

在持久industrial-app环境新增zai-sdk==0.2.3及缺少的cachetools==8.0.0。已验证import zai与zai.__version__=0.2.3；既有httpx/pydantic/pyjwt等复用，train/verl环境、权重未重装/下载。pyproject声明SDK固定版本，环境版本清单与SDK关键源码SHA持久保存。

当前profile：`configs/industrial/api_zhipu_judge_sdk_20261108.json`。glm-5.2单独走官方SDK与标准 `/api/paas/v4`；glm-5.3和glm-5.3-flash保留原httpx、Coding地址和温度0。SDK适配同时覆盖Provider与固定Judge测试，不只临时测试脚本。旧profile和历史请求保留。

SDK默认可能重试，项目显式max_retries=0；httpx也retries=0、禁代理环境和重定向。新增SDK温度/默认字段序列化归一化，在审批与预算预留前计算实际body；发出前钩子再次核对端点和完整body，SDK改写型号/输出上限则拒绝。成功或HTTP错误均保留原始响应JSON与usage，不能用请求model覆盖响应model；SDK解析异常也不丢已收到的原响应。费用结算、共享单在途/20次/500000单位、原未知占用、阶段门与首错熔断仍生效。普通paid=false，不继承标准路由的Coding无限额度。

## 一次真实结果

- 实际URL：https://open.bigmodel.cn/api/paas/v4/chat/completions
- 官方SDK create实发model=glm-5.2；响应原始外层model=glm-5.3。
- HTTP200；finish_reason=stop；正文OK；没有截断。
- 输入26、输出83（推理79已包含）、总109 Token。
- request_id：2026110821253477f0d9d532c647c9。
- reservation：6be55611e4e7466da0c7bf794aceecdf。
- wire body SHA256：8650d432df4243ea562900d601817e09bfab911d464850c3289b57c8061e7e31。

身份不一致，因此程序停止，identity未通过，无新阶段/总输出/用途/语义/训练accepted。恰好1请求，无自动重试、无其他型号请求、无后续JSON/长审阅。单次授权已terminal。官方SDK仍观察到同一外层型号不一致，原直接HTTP方式不是这一现象的充分解释；无法据此判定后台真实权重、5.2下线或自动映射。下一步持以上request_id向平台核对该Key/标准端点精确型号支持和响应model字段规则，不再付费重复同类探测。

## 验证、保存与恢复

全量310 passed、4 skipped（36.14s）；覆盖官方SDK真实序列化、max_retries0下429/500各仅1次、原始5.3字段不可改写、发出前wire变更拒绝、阶段门及其他两型号原路径。新增测试对SDK异常包装/导出位置的初始断言不符已修复，初始失败日志保留。就绪检查9用途0ready。

本轮前105份源码/配置/测试归档SHA读回核对；关键SDK源码SHA与环境版本单独落盘。旧6条reservation及reserved/settled收据SHA完全未改，当前现代账本7次/15829保守单位，原7492未知继续占用。普通paid=false、总输出白名单空。原教师1354/候选1258的SHA保持，数据库未reset/init，未训练；候选仍未accepted，旧容量恢复结果不是正式SFT。工件：`artifacts/industrial/glm52_sdk_probe_20261108`。
