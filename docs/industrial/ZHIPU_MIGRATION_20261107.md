> 后续接入已按用户确认切企业Coding Plan，以下标准Key/端点/估价作为历史保留。当前说明见 [企业端点迁移](ENTERPRISE_CODING_ENDPOINT_20261108.md)，验证继续停止。

> 2026-11-08费用审计覆盖：已修复循环、重复支付、并发在途、结算与恢复漏洞；付费仍暂停。新增按用途输出校准和完整任务额度闸门，当前20次共享批次不能覆盖40次任务额度，不能宣称Token充足。详情及实际212项回归见[API费用审计](/opt/data/private/AssetOpsBench/docs/industrial/API_EFFICIENCY_AUDIT_20261108.md)。禁止用未包含新费用保护的旧冻结源联网恢复。

# 智谱迁移与当前 API 费用协议（2026-11-07）

用户于2026-11-07明确授权：删除原调用Key，本项目后续远程大模型全部改用智谱。此要求覆盖旧手册、旧启动提示和旧模型选择；2026-11-05收紧费用的要求继续有效。旧实验、教师来源、评分和费用不能改名或清零。

## 已实施的配置

统一运行配置：`configs/industrial/api_zhipu_20261107.json`；加载器：`src/industrial_agent/api_config.py`。运行器、原型基线、教师采集、Judge、custom/Verl真实专家rollout均从该配置读取角色；Provider拒绝旧型号，不做隐式回退。

| 远程角色 | 新请求model |
|---|---|
| 监测/知识/工单专家，原型协调者，复用专家的辅助用途 | `glm-5.3-flash` |
| 后续新教师示范 | `glm-5.3` |
| 离线解释/引用Judge | `glm-5.2` |

这些是迁移选定型号，当前账号权限、结构化输出、工具闭环、usage、上下文和总输出约束尚未实测通过。三个角色采用不同具体型号，但均属GLM系列；不声称跨厂商独立或无相关偏差。旧315条有效审阅及抽样复用9条保留原网关/GLM-5.3来源，不能记为新glm-5.2实测。

HTTP端点固定为 `https://open.bigmodel.cn/api/paas/v4/chat/completions`，Bearer认证，继续使用已安装httpx，无需新增SDK/重装环境。保留推理开启，配置 `thinking.type=enabled`、`reasoning_effort=max`，不以关闭推理掩盖输出限额；推理强度变更须版本化协议。工具调用采用文档中的`tool_choice=auto`，保留工具回合`reasoning_content`。非流式/流式分别校验，不接受半截工具提议，自动HTTP重试为0。

本次“全部改用智谱”按API调用范围实施。本地可训练Qwen3-1.7B和已验收的Qwen Embedding/Reranker继续复用；没有下载替代权重、改基座或破坏两条训练路线。可选模拟用户/OCR仍关闭，候选API已改为智谱，但不代表相关接口已经实现。

原1354行及1258候选仍是真实旧教师DeepSeek来源，字节/SHA不变，不能标成智谱生成。共同对照配置单列`future_teacher`，`common_teacher`只描述旧数据来源。新专家环境需要重新冻结共同controlled协议及基线；旧33次403不能视为本地模型能力失败。旧冻结源可作离线证据，当前恢复入口拒绝不匹配新API profile的远程协议。正式SFT/GRPO/P14/P15没有因此获得验收。

## Key 存放与写入

旧受控文件 `/opt/data/private/.config/paratera/api_key` 已删除，Provider不再读取`PARATERA_API_KEY`。没有备份旧Key内容，也未修改只读参考项目；本地文件删除不等于在原平台服务端注销，该服务端操作未执行。

新受控文件：`/opt/data/private/.config/zhipu/api_key`。目录0700、文件0600；目前为空。只写Key本身的一行，不写`Bearer`前缀、变量名或JSON。建议从交互终端运行：

```bash
cd /opt/data/private/AssetOpsBench
/opt/data/private/industrial-persistent/bin/industrial-app-python scripts/industrial/set_zhipu_key.py
```

提示出现后粘贴Key并回车，输入不回显、不进入shell命令历史。也支持`ZHIPU_API_KEY`环境变量，优先于文件；项目不依赖旧供应商变量。不将Key发到聊天、写入仓库配置或日志。写入Key不会打开付费开关。

应使用智谱“模型标准API”的Key。官方说明模型标准API、个人/团队Coding套餐Key分类管理、互不通用；本项目使用通用模型API端点，不自动改为Coding套餐端点。

## 当前具体限制

权威控制文件：`/opt/data/private/industrial-persistent/api_spending_control.json`，任务预算：`configs/industrial/controlled_budget_20261105.yaml`。

1. `paid_api_enabled=false`，当前不允许项目付费请求；充值、写入新Key或切换供应商均不自动解锁。`total_output_limit_validated_models=[]`；仅打开paid仍不足以发送普通请求，精确型号必须完成总推理/输出约束验证。
2. 原批次ID、账本路径和收据目录不变，未创建新批次逃避旧开销。当前共享批次预留上限500000单位、20请求；按跨进程SQLite事务预留。输入上限64000 UTF8 bytes（含开销），输出单次最多2048 tokens。预留单位不是实际分词或人民币硬限额；未知usage不按0结算，保留预留。
3. 活动SQLite仍在本地 `/opt/industrial-runtime/api-spending/ledger.sqlite`，持久收据在private。若有旧收据但丢账本，必须对账后恢复，禁止清零重跑；旧13975次调用历史继续保留。
4. 每任务协调24步、每次专家委派8步、工具96次、API40次、输入输出合计120000 tokens、活动时间7200秒；共享批次限制可能先于单任务限制触达。协调输出512、专家2048、总结384 tokens；连续3次无效动作终止，等待审批不额外生成总结。
5. 输入过长拒绝并保留完整材料，不静默截断。超请求输出限额时拒绝向业务层交付动作、按真实usage结算并熔断整批；401/402/403亦熔断。未知用量、模型/格式错误、截断和基础设施失败保留，不当作成功。
6. 语义验收采用程序全量检查＋9组分层抽样＋异常源证据复核；不恢复全1354行16K/32K Judge审阅、盲目扩大输出重试、旧generous队列或重复教师采集。旧全量审阅/32K复审入口已明确拒绝执行，运行预算加载器拒绝generous。
7. 不静默换模型、关闭推理或降低推理强度。仍缺新账号真实契约验收；本地mock成功只能证明客户端行为，不能证明服务端账单硬上限。

当前不存在可供普通任务绕过总输出验证的探测开关。后续先准备极小串行契约验证协议（包含请求数、输入、输出、usage和失败熔断），保持普通业务暂停；没有实测证据不填验证名单，不自动发起18条抽样。

## 本地无API工作与恢复工件

`artifacts/industrial/zhipu_migration_20261107/`保存只读preflight、凭据迁移元数据（无Key）、恢复核查、原教师126例双库/trace重核、候选抽样请求包、回归日志和源码SHA清单。候选27个样本的新旧行号及内容已核对；18条新增请求仅离线准备，13条当前预留可容纳、4条输入超限、1条批次预留暂缓，全部未发送；候选仍NOT_ACCEPTED。

## 已核对的官方文档

- 接口、Bearer、Key类型：https://docs.bigmodel.cn/cn/api/introduction
- 专家型号：https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5.3-flash
- 教师型号/推理参数：https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3
- Judge型号：https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2
- Chat Completions：https://docs.bigmodel.cn/api-reference/模型-api/对话补全
- 输出及推理参数：https://docs.bigmodel.cn/cn/guide/start/concept-param

文档规定`max_tokens`限制生成长度、不是输入长度，默认可能为65536；项目始终显式传较小受控值。文档核对未替代“本账号、精确型号、推理加可见答案总计费输出”的真实验证，故验证名单保持空。
