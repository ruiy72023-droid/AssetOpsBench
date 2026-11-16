# Judge迁移DeepSeek Flash（2026-11-08）

用户提供智谱Coding历史型号自动切换截图，明确弃用GLM-5.2，要求所有活动用途换deepseek-flash，其他调用不变。本轮完成实际程序/配置迁移，未实际调用任何模型，未写入或读取DeepSeek Key值。

## 当前路由

| 角色 | 请求型号 | 服务端点 | 凭据 |
| --- | --- | --- | --- |
| 专家/原型协调 | glm-5.3-flash | https://open.bigmodel.cn/api/coding/paas/v4/chat/completions | 原智谱Key不变 |
| 教师 | glm-5.3 | 同上 | 原智谱Key不变 |
| 离线Judge | deepseek-flash | https://api.deepseek.com/chat/completions | 独立DeepSeek Key |

活动profile为configs/industrial/api_zhipu_deepseek_20261108.json。Provider、固定探测、Judge阶段门、候选审阅准备、双路线common_judge与配置示例均切换。历史profiles/收据/旧教师及Judge数据保持原型号，不改写为DeepSeek结果；历史Zhipu SDK适配只保留用于原工件离线回放，不再被活动路由调用。

依据官方文档 https://api-docs.deepseek.com/zh-cn/ 与 https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/ 。DeepSeek使用现有OpenAI SDK2.54.0，无需重装环境/依赖；thinking通过extra_body传入，启用thinking enabled/reasoning_effort max（文档支持max），保持非流式和显式max_tokens=2048待校准。思考模式temperature/惩罚项不生效，故不发送这些参数；top_p若指定则保留。不静默关闭思考或降低强度。

官方当前说明deepseek-flash服务已升级到DeepSeek-V4.1-Flash-1017，因此按用户指定的正式API名称请求，不将别名当作固定后台权重证明。具体响应model字段及身份一致性仍需本Key真实接入验证；本轮没有制造网络通过或Judge充分性accepted。

## Key保存

路径：/opt/data/private/.config/deepseek/api_key；目录0700，文件0600。
在交互终端运行（输入不显示、不进命令行历史）：

```bash
/opt/data/private/industrial-persistent/bin/industrial-app-python /opt/data/private/AssetOpsBench/scripts/industrial/set_deepseek_key.py
```

检查是否已保存，不显示Key：

```bash
/opt/data/private/industrial-persistent/bin/industrial-app-python /opt/data/private/AssetOpsBench/scripts/industrial/set_deepseek_key.py --check
```

工具先写同目录私有临时文件、fsync、读回核验后原子替换；存储/配额失败保留原Key文件。不会请求API、切换paid开关或重置账本。支持独立DEEPSEEK_API_KEY环境变量，但受控文件是建议入口；DeepSeek凭据绝不回退到ZHIPU_API_KEY或智谱文件。智谱set_zhipu_key.py仍只管理原智谱Key。

## 预算和状态

paid_api_enabled=false、总输出验证白名单空、generation_calibrations为空；20次/500000预留单位、64KB输入/2048输出、单在途、首错熔断、未知占用与无重试不变。DeepSeek账户额度/计费尚未确认，独立quota_scope和account_policy入口保留，不能继承Coding账户的5小时/每周无限声明。未来即便标记账户已确认，也必须提供独立绑定此Key的额度策略，不能落回智谱窗口。写入新Key不会自动联网或重启旧队列。

新Key身份/输出限额/JSON/代表性审阅依次校准，旧GLM身份测试授权均terminal，不能恢复。新阶段计划增加stage_contract绑定独立Key文件非秘密revision/SDK/预算/profile，保存Key后需按新revision准备具体有限测试；旧接受材料不自动迁移成DeepSeek accepted。两路线未来共同Judge需在新受控协议中冻结，旧训练容量/数据证据仍可追溯复用，候选未accepted，正式训练未开始。

## 本地验证

全量333 passed、4 skipped（39.16s），随后修正保留DeepSeek有效top_p并补用例，收尾专项26 passed（6.29s）。覆盖三角色端点/原智谱temperature0及正确Key头隔离、DeepSeek SDK思考参数/max_tokens实发一致、429/500不重试、无跨平台凭据fallback、未知独立额度拒绝、写Key权限与模拟空间错误保全、原字节/SDK/model读取及Judge阶段门。初始旧mock全局httpx.Client替换与SDK类型检查冲突已改为模块工厂注入；初始失败日志保留，非真实平台错误。

收尾就绪9用途0ready。本轮真实API0次，账本仍8次/15907保守单位（旧7492未知保持），既有预算开关/账目和已记录历史SHA不变。只读preflight核验环境/本地服务和原1354/候选1258 SHA，不reset/init、不重装权重、不训练。工件artifacts/industrial/deepseek_judge_migration_20261108。
