# 企业Coding Plan端点迁移（2026-11-08）

用户明确确认：企业Coding Plan允许自建Python工业多Agent程序直接调用，端点为`https://open.bigmodel.cn/api/coding/paas/v4`，支持本项目三个指定型号。该信息作为当前接入依据，不再要求用户换标准API Key；账号实际响应/总输出契约仍未被新网络请求验证。

## 当前已实施

- 新增版本化配置`configs/industrial/api_zhipu_coding_enterprise_20261108.json`；实际Chat Completions地址为`https://open.bigmodel.cn/api/coding/paas/v4/chat/completions`。历史标准配置`api_zhipu_20261107.json`原文/SHA保留。
- `api_config.py`切换新配置，精确校验企业Key产品类型、官方Coding地址和路径，不允许回退到标准端点或其他域名。provenance加入产品类型、套餐计费方式和“用户确认、尚未网络验收”标记。
- runtime、教师、Judge、单Agent/native基线及custom/Verl真实专家rollout继续从统一加载器取得端点；四个运行/比较/历史容量指针及模型清单示例同步。没有改写旧教师/旧冻结实验的实际来源。
- 三个模型仍为glm-5.3-flash / glm-5.3 / glm-5.2；thinking enabled、reasoning_effort max、无重试/无回退保持。Key继续复用`/opt/data/private/.config/zhipu/api_key`，未读取、展示、删除或重写；交互写入脚本提示改为企业Coding Plan Key。
- 持久API控制仅更新profile指针并记录enterprise产品/套餐计费元数据。paid仍false、型号总输出验证/用途校准仍空，所有数字限额、batch_id、本地SQLite账本和收据路径不变。
- 固定验证准备脚本不再套用标准API人民币单价：企业积分/人民币费用估计均记unknown/null，实际取决于账号积分规则、模型系数、缓存、时段和超额付费设置。原0.148853元仅属于已保留的旧标准端点准备记录，不能当新企业端点估计。项目不会开通或修改后台超额付费设置。

## 实际验证与保留状态

持久app解释器全量pytest tests/industrial：263 passed、4 skipped（31.83s），仅本地mock/scripted，新增覆盖三个型号请求均到Coding地址、旧标准配置不可作为当前profile、域名/路径/产品类型错误拒绝、所有活跃指针一致、套餐方案不误报标准API人民币费用。

只读preflight确认现有服务可达，原1354/候选1258 JSONL SHA未变；旧标准profile与当次executed_source_inventory中SHA一致。只读账本仍仅保留原1次真实尝试：reservation99ad898cabbf40f48bfaae31ace34fad，reserved3746、actual=NULL、http_429，原批次熔断未清除。旧固定授权仍USER_STOPPED/terminal，不自动执行未发送的两次。此次迁移新增真实模型请求0次。

新profile/代码SHA会使旧冻结协议与校准证明不再匹配，后续需重新冻结精确接入协议；这是协议来源隔离，不表示旧数据和训练容量/恢复技术证据作废。九用途ready仍0，候选NOT_ACCEPTED，正式SFT/GRPO/P14/P15状态不变。

## 后续边界

此前用户“中止验证”的要求继续有效。这里只完成配置、代码和本地测试，没有因端点确认自动恢复调用，也没有重新请求来确定旧429的业务码。

再次联网前需用户明确恢复验证；先依据平台记录对旧未知用量保留项核对结算，再准备绑定新端点/新源码的有限验证方案。不得直接清掉未知预留、删熔断表、复用旧授权，或因套餐有额度而恢复旧队列。新的验证仍保持串行/首错停止/不盲增输出，准确保存HTTP状态、业务数字错误码、响应SHA及真实或未知usage。

相关工件：`artifacts/industrial/enterprise_coding_migration_20261108`中的pytest.log、preflight.json、readiness.json、preservation.json与源码检查点。
