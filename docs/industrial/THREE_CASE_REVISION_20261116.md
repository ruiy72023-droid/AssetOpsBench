# 三项修订：离线准备，尚未在线采集

本修订对应用户要求：先准备diversity09护栏修复、short27通用决策指导、diversity23简洁引用指导及离线验证；当前35项固定批次收尾后再考虑新采集。用户确认DeepSeek可用，但本轮准备无模型请求。

修订工作区为 `/opt/data/private/AssetOpsBench-three-case-revision-20261116`，分支 `industrial/three-case-revision-20261116`，起点为原分支的 `5858c80`。原工作区源码、35项冻结清单和旧评分不变。不得将本工作区直接代入原35项启动器。

## 软件与指导变化

- 护栏识别多种英文主动／被动否定情态句，仅移除禁止语义所辖的一个动作动词；单独的后续执行、授权命令和双重否定仍拒绝。保留typed intent、工具白名单、精确审批绑定。此文字检查仍是保守启发式，不宣称完整自然语言理解。
- 通用指导区分“看到业务效果”“操作已核验”“允许完成目标”。状态unknown／pending／submitted不得finish；有界核验持续不可用且无新证据时应及时交接，不重建效果、不因超时断言失败。未包含任务ID、私有评分或场景答案。
- 指令通过当前状态引用工单和证书，不粘贴长ID／版本／哈希；必需结构字段仍使用真实完整标识，不凭空编造或截短。
- 不修改无进展实现或上限。真实本地状态库与dispatch测试证明第1、2、3次重复状态决策均可交接；第4次仍受NoProgress限制。不能把此证据解释为允许已耗尽后继续调用。

## 验证与范围

修订后的新增28项检查及既有委派回归合计61 passed。首次运行记录保留：双重否定漏拦截1项失败，历史运行目录缺失造成31项夹具错误；前者已修复，后者改用现有冻结请求的精确SHA、原数据行SHA和消息核对作为单元夹具。没有重建丢失的教师trace，也没有用该夹具变更旧数据准入。

原diversity09被拒绝委派在原可见状态下离线重放通过，只获得read_or_propose绑定；三项34个历史协调请求追加指导后均不超过96000 bytes，最大60971。此检查不保证未来动态轨迹的长度或教师策略成功，执行时硬限制仍保留。

证据位于原工作区 `artifacts/industrial/execution_20261116/`：

- `three_case_revision_tests.xml`：首次失败和夹具错误保留。
- `three_case_revision_fixed_tests.xml`：新增28项通过。
- `three_case_revision_combined_tests.xml`：合计61项通过。
- `three_case_revision/manifest.json`、`protocol.json`、`offline_readiness.json`：冻结来源及三项未激活计划。
- `three_case_revision/historical_input_size_and_api_audit.json`：历史输入尺寸及账目核查。

## 接续

仅本地校验命令：

```bash
PYTHONPATH=src /opt/industrial-envs/env-app/bin/python scripts/industrial/prepare_three_case_revision_20261116.py check
```

准备器只有prepare和check，无execute或HTTP模式。三个计划名为 `plan_NOT_ACTIVATED.json`，没有生效的控制文件或外发批准。

下一阶段需先完成原35项各批及用户指定diversity27的429补执行；随后绑定本修订提交、来源、适用协议、实际外发范围、独立记账和每项一次的新执行入口。三项使用同一修订版本、原public/private判据及模型预算；保留旧尝试，不能把重跑算新机制或修改首次成功率。新的完整轨迹需来源核验和独立语义审阅后才可纳入最终冻结数据。本次准备不增加训练行，不启动统一17、dev42、SFT或test。
