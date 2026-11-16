> 2026-11-08最新finish修复：保持1.7B。原row66是draft-only任务，旧输入未内联真实proposal。新goal-scoped输入保留全部原可见状态，另列state95当时可读取且哈希匹配的草案/执行记录，明确不证明actor已读；无未来结果/隐藏答案。一次真实新协议测试仍8192/max思考，输出1488（推理1307）、完整JSON acceptable，输入15220/总16708，闲时估0.021172元。旧cash halt/原费用保留，单次新输入诊断授权terminal，不开普通队列、不升16K。原共同样本仍6/27，不自动转7/27或训练验收。现代18次138029单位，5元累计高峰上界0.389072；353 passed/4 skipped。报告：/opt/data/private/AssetOpsBench/docs/industrial/FINISH_REVIEW_REPAIR_20261108.md。

> 2026-11-08最新实际进展：5元DeepSeek校准/抽样已启动且首错停止。跨进程现金预留/高峰结算/未知保留/恢复旧库拒绝已落实；v2累计40=旧8+至多32新增、1M单位，普通paid=false。9次真实DeepSeek/105414Token，闲时估0.173364元，本地高峰上界0.346728。5次校准通过，27样本仅6条完整acceptable；行66输出8192全推理、正文0、length，现金额度已halt，无重试/扩输出。旧8条账与原数据SHA保留，现代17次121321单位；344 passed/4 skipped。4条超限仍隔离，本地无损新编码未验证模型理解，候选/正式训练未accepted。最前闸门是finish类上下文与输出预算，不是余额；不得自动续额度。报告：/opt/data/private/AssetOpsBench/docs/industrial/DEEPSEEK_CALIBRATION_AND_STOP_20261108.md。

> 2026-11-08最新覆盖：用户弃用GLM-5.2，活动Judge已改deepseek-flash，标准DeepSeek端点/OpenAI SDK、思考enabled/max；专家glm-5.3-flash和教师glm-5.3原Coding调用/Key不变。新profile api_zhipu_deepseek_20261108.json。DeepSeek Key位置/opt/data/private/.config/deepseek/api_key，运行scripts/industrial/set_deepseek_key.py隐藏输入（0600/原子写/失败保留），目前未写入。独立账户unknown，不继承Coding无限；paid=false，0真实API/旧账仍8次15907单位，不恢复旧队列。全量333通过4跳过，收尾专项26通过；旧数据/训练证据不重标。报告：/opt/data/private/AssetOpsBench/docs/industrial/DEEPSEEK_JUDGE_MIGRATION_20261108.md。

> 2026-11-08最新覆盖：GLM-5.2已改官方ZhipuAiClient/zai-sdk0.2.3（持久app新增SDK及cachetools，训练环境不动），标准端点不变；其他两型号保留原HTTP/Coding。当前profile=api_zhipu_judge_sdk_20261108.json。按示例temperature1.0实际SDK0.99，思考enabled/max，微小测试上限2048，重试0。真实单次请求5.2仍响应外层5.3，HTTP200/OK/stop，输入26+输出83=109（推理79已含），request_id 2026110821253477f0d9d532c647c9。已停/授权terminal，无后续请求或accepted；310 passed/4 skipped，9用途0ready；paid=false/旧账保留。先请平台解释精确型号与响应model规则。报告：/opt/data/private/AssetOpsBench/docs/industrial/GLM52_OFFICIAL_SDK_VALIDATION_20261108.md。

> 2026-11-08最新状态：用户确认当前5小时/每周积分无限、超额开启，account_quota已显式配置且保留有限窗口/系数/费用入口；换Key/profile需重新确认，不影响原项目20次/500000单位/2048等保护。首批实际2次：教师通过，Judge请求5.2但响应标注5.3并1024截断，第三条未发，无重试，9用途仍未ready。已核对实发SHA/冻结源，客户端未换型号；官方文档未证明5.2全平台下线。报告：/opt/data/private/AssetOpsBench/docs/industrial/ACCOUNT_QUOTA_AND_FIRST_CALIBRATION_20261108.md。

> 2026-11-08新Key最新验证：保持Coding端点，glm-5.3-flash真实1次HTTP200/native工具测试通过，输入205/输出50/总255（推理37已含）。普通paid仍false，旧两次7492未知预算/收据/halt保留，仅本次独立单次诊断授权已terminal，不自动恢复业务。283本地回归通过；后续仍需独立预算总输出/用途校准。报告：/opt/data/private/AssetOpsBench/docs/industrial/KEY_ROTATION_TEST_20261108.md。

> 2026-11-08最新运行状态：企业Coding端点单次请求HTTP429/1113账户欠费后已停止，无重试；新失败usage未知、3746预留保留。旧未计费确认仅适用原请求，不能清新账。普通paid=false。详见ENTERPRISE_SINGLE_PROBE_20261108.md及PROGRESS顶部。

> 2026-11-08最新企业端点覆盖：用户确认企业Coding Plan允许自建工业Agent及三个指定型号，当前profile为configs/industrial/api_zhipu_coding_enterprise_20261108.json，Chat地址https://open.bigmodel.cn/api/coding/paas/v4/chat/completions。复用现Key；不再要求标准Key。263本地回归通过、0新增真实请求；用户中止仍有效，paid=false，旧429未知预留3746及熔断不清除，不自动重发。旧约0.15元标准API估算不适用于企业套餐。详情：/opt/data/private/AssetOpsBench/docs/industrial/ENTERPRISE_CODING_ENDPOINT_20261108.md。

> 2026-11-08费用审计覆盖：已修复循环、重复支付、并发在途、结算与恢复漏洞；付费仍暂停。新增按用途输出校准和完整任务额度闸门，当前20次共享批次不能覆盖40次任务额度，不能宣称Token充足。详情及实际212项回归见[API费用审计](/opt/data/private/AssetOpsBench/docs/industrial/API_EFFICIENCY_AUDIT_20261108.md)。禁止用未包含新费用保护的旧冻结源联网恢复。

> 2026-11-07最新覆盖：用户已授权全部**远程API**迁移智谱。旧Key文件已删除；当前配置`configs/industrial/api_zhipu_20261107.json`，新Key位置`/opt/data/private/.config/zhipu/api_key`（0600）。paid仍false、总输出验证名单仍空，不自动续旧队列。专家glm-5.3-flash／未来教师glm-5.3／Judge glm-5.2；本地训练/RAG权重复用，旧教师数据真实来源不改。完整状态与写Key命令见[智谱迁移说明](/opt/data/private/AssetOpsBench/docs/industrial/ZHIPU_MIGRATION_20261107.md)。下方旧API型号、旧Key路径及generous要求仅作历史，不是当前调用授权。

> 2026-11-06恢复更新：优先阅读/opt/data/private/工业多Agent项目_新终端交接说明_20261106.md。迁移已完成；Verl49K20→21也已验收。下方“仍在途/备份排队”是旧迁移记录，以latest_backup.json及当前工件核对；不得重新安装已验收环境。付费API暂停、模型总输出限额未验证。

# 持久环境、数据库备份与新容器入口

2026-11-05迁移。只要`/opt/data/private`保留且新容器Linux/glibc/GPU驱动兼容，下面的Conda环境文件可直接复用，不再依赖旧容器中的虚拟环境目录。完整新容器丢失恢复尚未实际演练，不能把备份/路径准备称为跨容器无损自动恢复。

## 三个独立Conda环境

|角色|Conda名称|Python|路径|
|---|---|---|---|
|应用/API/四Agent|industrial-app|3.13.12|/opt/data/private/miniconda3/envs/industrial-app|
|自实现训练|industrial-train|3.10.21|/opt/data/private/miniconda3/envs/industrial-train|
|Verl训练|industrial-verl|3.10.21|/opt/data/private/miniconda3/envs/industrial-verl|

激活（选择一个）：

```bash
source /opt/data/private/industrial-persistent/activate-app.sh
# 或 activate-train.sh / activate-verl.sh
```

也可不激活，直接使用：

```bash
/opt/data/private/industrial-persistent/bin/industrial-app-python -m industrial_agent --help
```

相应有industrial-train-python、industrial-verl-python。激活脚本设置项目PYTHONPATH、禁用用户site-packages及NFS字节缓存写入。没有更改用户其他Conda环境或参考项目；自实现环境原继承的包已经独立复制，不再依赖llama_v7的site-packages。原venv保留，当前采集进程不被打断。Verl入口已接受专用持久prefix，不依赖旧路径字符串检查。

## 已完成的校验

- 运行依赖版本与原环境一致；Conda安装工具pip/setuptools/wheel存在明确记录的差异，模型/训练库没有升级。
- 包文件逐一比对：app10760、train28985、verl39197，共78942个非缓存文件，SHA全匹配。pip由Conda管理，不复制旧venv的bootstrap pip。
- 三环境pip check通过；app回归184通过、3跳过（训练依赖不在app中）；恢复前检3通过；train目标函数5通过及RTX3090 BF16反向有限；Verl官方5模块、BF16和FA反向通过。
- 新环境已注册到private中的Miniconda。每个环境migration_complete.json记录验收与路径；完整工件见artifacts/industrial/persistent_env_migration_20261105。
- 复制Verl约1GB libtorch_cuda.so时出现close EIO；同步分块dd补传后mv也曾返回EIO，但重查目标确认已完成，目标fsync与源/目标SHA一致，后续真实GPU验证通过。保留日志，不把终端操作说成杜绝NFS错误。

## 其他持久目录

- /opt/data/private/industrial-persistent/rag：当前语料/索引，静态文件逐项读回校验。
- /opt/data/private/industrial-persistent/documents：原始PDF副本。
- /opt/data/private/industrial-persistent/service-static：CouchDB程序、安装包和配置。目录700、凭据文件600，不含运行中的data目录。
- /opt/data/private/industrial-persistent/upstream/verl-v0.6.1：含Git元数据的固定源码，提交d62da4950573d7a4b7ef2362337952e7ab59e78d。
- /opt/data/private/industrial-models：已有三模型持久副本。
- /opt/data/private/industrial-persistent/toolchains/cuda-12.6.3：233MB独立CUDA SDK，逐文件校验及nvcc探测通过，正常恢复无须重新下载。

CouchDB实时库仍是/opt/industrial-services/data，SQLite实时库仍是/opt/industrial-runtime/runs；当前private为NFS4 soft，未验证SQLite锁/fsync和实时数据库恢复语义，不绕过项目的NFS拒绝检查。静态环境/资料与数据库备份可以保存到private，并不意味着实时数据库也应直接放在同一文件系统上。

## 已安排的备份与入口交接

后台scripts/industrial/deferred_persistent_backup.py等待当前采集等写进程自然结束，不kill任务。随后：

1. 向private中的industrial-persistent/backups/<时间>/导出CouchDB和运行/SQLite/RAG包。
2. SQLite使用backup API和integrity_check，Couch导出及归档做读回哈希检查。验证成功才发布complete.json及latest_backup.json；不把跨库导出声称为跨库原子事务。
3. 等旧解释器进程（含只读监控）退出后，将/opt/industrial-envs/env-*原目录保留为*.before-persistent-20261105，再建立指向新Conda环境的兼容链接；RAG同理。实时数据库位置不变。

当前是否完成请查看：

- /opt/data/private/industrial-persistent/backup_events.jsonl
- /opt/data/private/industrial-persistent/latest_backup.json（只在完整备份验证后出现）
- /opt/data/private/industrial-persistent/deferred_backup.log

**当前批次仍执行时，最新全局备份尚不能保证已生成，不能立刻释放容器并假定在途任务无损。** 已完成任务另有原有逐episode持久检查点；旧11月3日全局恢复包不代表当前所有状态。

## 新容器使用

先确认private挂载存在。用持久app解释器准备兼容路径、恢复服务程序并从最新完整备份恢复：

```bash
/opt/data/private/miniconda3/envs/industrial-app/bin/python \
  /opt/data/private/AssetOpsBench/scripts/industrial/bootstrap_persistent.py \
  --start-service --restore-latest
```

该命令保留已有环境路径、业务数据库和运行目录，不覆盖现有状态、不初始化旧业务库。它在业务恢复前校验运行归档及Couch文件，恢复SQLite到本地。没有latest_backup.json时会失败，需要先核对可用检查点，不能猜测恢复代际。

恢复后再核验服务、GPU、原始操作回执和版本；按PROGRESS及冻结source_bundle恢复对应批次/训练检查点并resume，不重复init/reset。此入口不自动重启全部后台任务，也不恢复未保存的GPU进程。首次换容器仍应实际完成一次端到端恢复验收。
