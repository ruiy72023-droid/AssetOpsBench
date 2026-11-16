# V21 首批五项执行适配：等待新增智谱外发授权

2026-11-15。本文件接续 V21_LOCAL_PREP_RESULT_20261115.md，补齐该文件记载的本地执行入口缺口。历史说明包与哈希保持不变；新操作不借用已关闭九项授权。

## 本地完成情况

新增入口：`scripts/industrial/run_v21_first5_20261115.py`。新操作身份为 `v21_mismatch_first5_execution_20261115`，产物目录 `artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/`。

入口提供prepare、check、execute。prepare只生成本地计划、记账配置和否定授权模板，不调用旧prepare，不写生产账本或正式指针。execute必须明确提供新增授权文件，验证肯定批准、用户指令来源、有效期、本批清单和外发范围SHA、五项顺序、端点与模型；每次预约实际API请求之前再校验一次。费用政策文件中的肯定标记仅表示用户已授权费用偏好，不能单独授权外发。

业务源码仍绑定原V21；沿用原记账传输、真实回执与用量结算，保留串行锁、防重复请求和完整历史账本。批次在任何运行前写入排他启动标记；已启动批次不能自动恢复或重放。每项最多一次；原定普通质量失败隔离并继续剩余固定项，无补位；安全实效、未知结果／用量、来源／运行／提供方错误暂停剩余请求。结束时逐项登记完成或未执行，关闭操作；未知用量仍须核账，关闭不等于结清。

23项离线检查通过，覆盖缺失／错误／过期／篡改／扩大范围授权拒绝、原输入篡改拒绝、关闭和STOP拒绝、串行一次及不可重放、普通质量失败继续、安全和未知用量停止、异常后关批，以及临时账本中真实用量结算和重复记账拒绝。测试禁用socket连接，不初始化GPU或业务运行时，不写生产账本。原20项结果保留为offline_checks.xml，补充篡改和停止检查后的23项结果为offline_checks_v2.xml。

生产只读预检及清单校验见 [read_only_preflight.json](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/read_only_preflight.json) 与 [清单](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/manifest.json)。没有创建肯定外发授权或执行启动标记。新API调用0。离线检查不是运行成功或教师语义质量接受的证据。

## 具体授权请求

请求仅限 [egress_request.json](../../artifacts/industrial/data_diversity_revision_20261113/v21_first5_execution_20261115/egress_request.json)，顺序：

1. diversity_train_10
2. diversity_train_16
3. diversity_train_17
4. diversity_train_12
5. diversity_train_18

每项最多一个完整episode，各episode可包含规划和专家所需的多次API请求；不是五次HTTP请求。保留原固定上下文、输出、步骤和循环保护，不为失败追加运行或修改运行时。

接收方为智谱，端点 `https://open.bigmodel.cn/api/coding/paas/v4/chat/completions`；教师glm-5.3，专家glm-5.3-flash。外发只包含五项的公共目标／权限、正常运行时可见状态、模拟审批和撤销、设备／工单证据、任务内生成历史、运行提示／工具契约及冻结语料中的检索片段。私有评分答案、种子和夹具脚本直接留本地；干预导致正常状态中可见的方案变化属于此次授权范围。不会发送整份语料、源码库或密钥。未来消息依赖模型输出，无法预先编造逐请求正文；每次实际正文与用量单独记录。

操作清单SHA256：`f37194eaa5ff21d5f06bea0e3cfb552d272ac25953c2f21d99f1850e974fc4ac`。新增批准须绑定该清单与egress_request.json实际SHA；否定模板不可直接当授权。若用户批准，再根据该真实指令建立授权收据，并限定有效期（建议批准后24小时）；不从旧收据复制批准。

费用遵循最新指令：智谱不设费用护栏，继续实际记账。后续DeepSeek关注API实际用量，以完成已规划任务为目标，不设僵硬财务限额；但该费用偏好不代表已经授权未来尚未冻结的DeepSeek正文。

## 批后边界

执行五项后保留失败和逐项缺口，不自动开启第二批或统一17，不做dev42、test或SFT。按完整episode做来源／格式／边界筛查；有资格的轨迹才准备DeepSeek逐行审阅正文，冻结行号、原输入、实际请求数量和哈希后单独提交新增外发范围。本次智谱授权不包含DeepSeek外发。1032离线视图仍非正式SFT接受，不激活训练指针。
