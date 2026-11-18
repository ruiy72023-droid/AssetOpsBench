# 正常主评测接续入口（2026-11-17）

**2026-11-18修订4B新轮已自动暂停封存**：normal_base_readiness_4b_8a8255368ae7已2项失败／7项未启动。两项均连续3次无效动作拒绝，不是128万tokens耗尽；无实际处置／恢复。52专家请求／954738外部tokens＋581305本地tokens，当前未知0／在途0，历史6未知另列，819来源核验通过。STOP／旧失败保留，模型服务已关闭；依赖版本失效粒度与草案措辞仍待复核，不将全部失败归因模型。8B未批准未启动，不重开execute；无新增训练行，未SFT／GRPO／test，第7步未结案。见[终态及剩余问题](READINESS_BASE9_TERMINAL_20261118.md)；机器节点base9_readiness_4b_direct_v1/terminal_checkpoint.json。下方“执行中”为历史快照。

**2026-11-18修订后4B新轮已批准且实际启动**：normal_base_readiness_4b_8a8255368ae7，用户call_aae247ac93304589a330952de9e82e44/question0实际grant及started已写入，代码931bfd3／工作区coordinator-readiness，819来源与账本核验通过。native32768＋推荐采样＋字段／交接修复，原九项串行执行；先查本包execution_checkpoint_started及实际trace／结果／账本／STOP，不重开execute。8B未批准、不自动切换；未SFT／GRPO／test。见[本轮实际执行与恢复](READINESS_BASE9_EXECUTION_20261118.md)。下方待批准／未开始均为历史快照。

**2026-11-18新本地修订终态**：独立工作区coordinator-readiness／931bfd3已实现推荐采样、原生窗口、动作字段合同、来源交接与声明式审批文字误报修复；122回归、最终4真实脚本闭环、108份输入原生窗口核验通过，非模型提效证明。按用户新指示取消余36本地对照；保留12／106835本地结果，0新增外发／训练行。4B直接9项与8B备用独立包各819来源／27角色检查完成，均待具体新批准、无started，不自动切换、不续旧轮，未SFT。见[实际修订及直接基线范围](COORDINATOR_READINESS_DIRECT_BASELINE_20261118.md)；机器入口coordinator_readiness_20261118_v1/checkpoint.json。

2026-11-18失败归因补充：见 [新轮两项失败复核与4B协调能力评估](DIRECT_GUARD7_FAILURE_REVIEW_20261118.md)。已确认thinking仍使用贪心、短上下文启用YaRN及服务端采样参数限制；它们是待受控验证的配置风险，未证明修正后的增益。本次仅只读分析，0模型／专家新请求；原轮暂停、数据／权重／评分和授权范围不变。

**最新基线终态（2026-11-18）**：normal_base_guard7_ec300e28b4d8在昨晚23:32按连续两项失败自动暂停封存，第三项及余7项未启动。两项均BUDGET_EXHAUSTED，直接为下一调用保守Token预留超128万；未完成工单／实际处置／恢复。70专家请求／1723190外部tokens、642295本地tokens，当前未知0／在途0，历史6未知分列；634来源及检查点核验通过。STOP保留、常驻服务已关、无新增训练行；九项整轮未完成，第7步未结案，未SFT／GRPO／test。先读[本轮终态及第二项结果](DIRECT_GUARD7_BASELINE_TERMINAL_20261118.md)，机器节点base9_guard7_direct_v1/terminal_checkpoint.json。下方运行中均为历史快照。


**正式基线已启动（2026-11-17）**：normal_base_guard7_ec300e28b4d8的真实grant与started均已写入，九项正常dev原始4B＋固定专家串行执行中；入口run_formal_guard7_base9_20261117.py，禁止重开execute。恢复先查base9_guard7_direct_v1的execution_checkpoint_started、实际日志／逐项结果／账本／暂停文件。下方“未启动”均为历史快照；不含外部独立审阅、SFT／GRPO／test。


**最新直接基线批准（2026-11-17）**：用户call_ecdcaa828ec74e77a5e668ff69fb4b15/question0已批准normal_base_guard7_ec300e28b4d8正式正常9项原始4B新轮，具体grant写入；不再以训练侧两项重测或扩42作前置。软件fff056f，三项护栏策略及thinking固定；634来源／27角色检查／2入口测试通过。先查base9_guard7_direct_v1的approval_checkpoint、started、日志／结果／账本，不重开execute。不含外部独立审阅、原42、SFT／GRPO／test。见[直接九项基线](DIRECT_GUARD7_BASELINE_20261117.md)。旧“无正式基线批准”仅是历史快照。


**最新终态与修订（2026-11-17）**：训练侧对照baseline_train_pairs_d5020e10e3df已两项失败后暂停封存，第三项及后续10项未启动；27请求／436613外部tokens、138150本地tokens，当前未知0／在途0，历史6未知分列。600来源及两份14文件检查点核验通过。独立修订源AssetOpsBench-no-progress-seven-20261117／e260143已实现无进展上限7、版本化原文交付进展、专家无进展返回协调者；128相关测试及8真实Runtime脚本闭环通过，尚无新版本模型／外部调用或提效证明。旧失败／STOP／数据保留，不重开execute；未正式新基线／SFT／GRPO／test。先读[终态与三项护栏修订](NO_PROGRESS_SEVEN_HANDOFF_20261117.md)，机器入口no_progress7_handoff_v1/checkpoint.json。下方运行中均为历史快照。


**最新实际执行（2026-11-17）**：baseline_train_pairs_d5020e10e3df的真实grant及started已写入，训练侧成对完整任务串行运行中。软件516dd61；先查baseline_full_development_v1的execution_checkpoint_started.json、实际日志／结果／账本／暂停文件，禁止重开execute。下方“服务准备中／待批准／0请求”均为历史快照，不作当前用量。正式基线、外部独立审阅、SFT／GRPO／test均未启动。


**最新实际批准（2026-11-17）**：用户call_18942837d1f94fd590e00e2df4d36584/question0批准baseline_train_pairs_d5020e10e3df训练侧完整成对对照；精确grant已写入，本地服务准备中。最多12次任务／1440专家请求／1536万任务tokens，条件化确认及停止规则不变。恢复先查baseline_full_development_v1的started、日志、结果、账本，不重开execute。下方待批准均为旧快照；不含正式基线／外部独立审阅／SFT／GRPO／test。


**最新基线性能改进（2026-11-17）**：独立工作区AssetOpsBench-baseline-performance-20261117，软件516dd61。30次本地4B／234804tokens完成，开发参考一致性current 1/6、thinking 3/6、示例2/6；独立确认current 2/6、thinking 3/6。52相关测试及8实际Runtime脚本闭环通过；只支持thinking进入完整任务试验，未证明episode提效或30%。新训练侧成对包baseline_train_pairs_d5020e10e3df冻结600来源，最多12次执行／1440专家请求／1536万任务tokens，具体新批准待核对，0外发／无grant／无started。本地服务已关闭，原225／261／418来源、STOP及数据不变。正常42扩展仅设计，原9和旧42保留，未正式新基线／SFT／GRPO／test。先读[本地结果与完整对照范围](BASELINE_PERFORMANCE_LOCAL_20261117.md)，恢复节点baseline_performance_v1/checkpoint.json。


**最新本地准备（2026-11-17）**：交接实际状态复核一致；原始4B至少30%是待测目标，九项完整dev须至少3成功，不能作为反复重跑或启动门槛。独立修复源17e5260明确跨角色回执证据ID、未来草案措辞及固定控制schema限制；161相关回归／4真实Runtime脚本闭环通过，0模型或外部调用，非模型提效证据。新包normal_teacher_647b8e21419a冻结418来源，显式关联最新两失败与一未启动，最多360请求／384万tokens；旧grant实测拒绝，新grant／started／请求均0。225／261原冻结源、STOP及1449／1198数据SHA一致，原失败封存，第7步未结案，未启动新基线／SFT／GRPO／test。先读[30%目标复核与本地准备](BASELINE_TARGET_AND_INTERFACE_PREPARATION_20261117.md)，机器节点interface_preparation_v1/checkpoint.json。


**最新终态：新批准补采已暂停，实际软件缺陷已修复**（2026-11-17）。`normal_teacher_ac98e917d121`已执行2项完整失败、1项未启动，67请求／1104609tokens，当前未知0／在途0；没有合格episode或新增训练行，整轮未完成。第二项确认受到委托切换的循环检测误拦，原结果及失败保留；另修复业务提案文字误报。独立修复提交`0858833`，143相关回归及4训练侧真实Runtime脚本闭环通过，尚未证明模型能力改善。先读[终态、原因修复与恢复节点](TEACHER_FAILURE_REPAIRS_20261117.md)和[实际执行封存](TEACHER_EXPERT_REPORT_EXECUTION_20261117.md)。本包started／QUALITY_PAUSE／STOP及所有旧STOP保留，禁止重开或在旧批准下续跑；261／225冻结来源与1449／1198数据SHA核验一致。当前仍是第3步修订验证／第5步补采暂停，第7步未结案，新基线／SFT／GRPO／test未启动。下方“执行中／无grant”均为原时间快照。

**最新接续：原因对应修订与新的待批准补采包**。优先读[本次产物及恢复边界](FAILURE_TARGETED_IMPROVEMENTS_20261117.md)。实际专家输入冲突修复、83测试及4真实专家脚本闭环通过，非模型改善证明。新包normal_teacher_ac98e917d121冻结261来源，统一输入字节128000候选，其余Token预算不变；旧批准不可复用，当前0调用／无新grant／无started。旧失败／STOP／225来源及数据权重不变；保持SFT前边界，第7步未结案。下文为历史记录。


**最新接续：执行门禁修复 `ceb5468`**。先读[本次修复与容量限制](EXECUTION_GATES_REVISION_20261117.md)和[关机恢复入口](SHUTDOWN_RESUME_20261117.md)。实际新补采已暂停且结算59／885377、未知0／在途0，首项输入字节门禁阻断、第二项用户中断、第三项未执行；旧summary／QUALITY_PAUSE不能当两项完整质量失败。新独立执行器已修复接线，63测试及12实际专家上下文无损核验通过，未提高上限；失败请求96221→95631字节，后续整条容量仍未证明。本轮没有新外发，旧225来源和STOP不变，禁止重开execute；基线两项NoProgress并非Token耗尽，数据／权重不变，第7步未结案，不SFT／GRPO／test。


**最新实际修复：`5c569f3`**，见 [当前／历史报告冲突解决与真实效果](CURRENT_REPORT_CONFLICT_FIX_20261117.md)。已修改实际中文输入，旧摘要和按引用读取报告移至历史区，当前审批／撤销／回执独立保留，34测试及4训练侧脚本闭环＋6错误拒绝通过。5次本地模型诊断未证明协调能力改善。新三项教师包 `teacher3_current_report_repair_v2` 已冻结、显式关联旧失败，未有grant或started，225来源SHA一致；原准备包已STOP，旧外发批准不得复用。正常基线暂停；将来新轮与旧失败／中断分列，不以基座高通过率作启动门槛，后续SFT同协议比较。数据和权重不变，第7步未结案，当前1—8步之后停止，不SFT／GRPO／test。


**最新本地准备检查点 `5d0c1a8`**：见[正常示范补采本地准备](NORMAL_DEMONSTRATION_PREPARATION_20261117.md)。工作区 `/opt/data/private/AssetOpsBench-normal-demonstration-prep-20261117`；338来源及三份STOP核验通过，精确operation收据用量和历史全局未知分列。来源时态候选已本地接线，28测试、训练侧4脚本闭环＋6错误拒绝通过，未证明模型策略改善。v3补采提案仍未授权、不可执行，先补新执行包与整episode校准，再冻结确切外发清单；不扩大旧批准。本轮0模型调用／0外发／0新增训练行，基线继续暂停，第7步未结案，不SFT／GRPO／test。下文均保留历史时态。


**当前状态（接续优先读本段）**：正常基线暂停，2完整失败／1用户中断／6未启动；不重开任何旧execute或解除STOP。协调者改进工作区最新检查点f36272c：合同／索引60次本地诊断与动作编码48次均完成，新增外发0、权重更新0。动作编码合法率两组均12/12，参考动作匹配3/12、4/12与对照相同，尚无完整闭环改善证据，不采纳为已验收基线协议。20项相关测试通过。下一版执行器已固定连续2项完整失败或同类记录阻塞重复即暂停，禁止自动重跑；不追改旧冻结包。当前第7步未结案，不启动SFT／GRPO／test。下一步应优先补正常闭环完整示范及协调能力训练方案，不能继续用暂停的dev9试错取得高分。详见[改进结果](COORDINATOR_IMPROVEMENT_RESULT_20261117.md)；下面“运行中／准备中”均为历史增量。

用户要求完成新计划第1—7步，第7步结束立即停止，不启动SFT。新工作区`/opt/data/private/AssetOpsBench-normal-primary-20261117`，分支`industrial/normal-primary-20261117`，首个检查点9627d29，审阅／精确文件接续检查点492eb98；该工作区`docs/industrial/NORMAL_PRIMARY_EXECUTION_20261117.md`为详细增量。工件共享`artifacts/industrial/normal_primary_20261117/`。

当前已完成：角色目标、正常场景信息充分性、真实Runtime／CouchDB可达性13项及6种错误拒绝；1198条训练匹配审计；本地提示开发／确认72次调用和独立语义审阅43次。中文通用提示开发6/12、确认10/12合理，原提示2/12、4/12；这些是单步诊断，不能称完整episode成功率。正常任务一台设备、三个训练共享机制，九项dev不是九种独立故障，更不是未见机制泛化。

当前三项开放式补采已开始，使用glm-5.3教师＋glm-5.3-flash专家各一次；随后来源核验、整episode独立审阅、冻结新训练版本及必要的精确文件检查，再执行九项本地原始4B＋固定专家正常基线。失败保留、不自动重跑，不因原始基座失败就换题或改评分。

真实具体外发批准：request_user_input_async/call_a7f3799ab6954bc4abc7dda906cc2293/question0，“批准上述第1—7步固定外发范围”。范围文件为新工作区`docs/industrial/NORMAL_STAGE1_7_EGRESS_SCOPE_20261117.json`，实际批准工件`normal_primary_20261117/explicit_user_stage1_7_grant.json`。此前DeepSeek诊断外发曾被自动审批拒绝，未绕过；已用这次真实答复绑定43个固定请求，43次已实际完成。

重要工件：`prompt_selection.json`、`prompt_semantic_review/semantic_summary.json`、`reachability_v4/summary.json`、`training_match_audit.json`、`information_sufficiency_audit.json`、`resource_check.json`、`teacher3/`。后续`final_candidate/`与`base9/`必须以实际结果为准，不能提前标记通过。接续前查started、实际响应、账本、STOP和检查点；不重开已经执行的固定任务或审阅。新数据保留原1449／1198字节前缀和旧251条排除，仅整条合格新轨迹可加入新版本。

原dev42保留5个完整失败、1个用户中断、36个未启动。它的STOP不解除，不用其未完成结果激活SFT；新正常主协议另建。正式SFT指针仍未激活，现有旧42门禁不能用于新主评测。

最新：三项已全部执行，0合格完整episode，未发送补采轨迹审阅、未添加训练行；原归档1449／视图1198字节不变。首项专家输出截断，另两项步骤预算耗尽。护栏误拦截已用原输入复现，在新的AssetOpsBench-normal-guard-revision-20261117工作区修订（0f79c4d），93项相关测试、reachability_v5_guard_revision的13项真实环境及6种错误拒绝通过。旧工作区源和成绩均不改。normal_prebase_readiness.json已绑定新软件证据、原文件精确技术证据和停止边界；九项基线准备中，尚未发送。专家仍max推理／8192输出，重复截断诊断已记录，未混入新上限或新推理强度。

base9/started.json已写入，九项正常基线现已启动（工作区护栏修订分支7a22e84）；不要重开execute或重发任务，先查base9_execution.log、case结果和实际账本。最终第7步结案文件尚未生成。

最新用户指令：“既然你都建议了，为什么不现在实行呢？”据此已暂停base9：user_pause_disposition.json记录首项用户中断、0完整质量结果、8未启动，10请求157491已知tokens、未知0／在途0；旧STOP保留，不重开旧execute。新工作区AssetOpsBench-expert-budget-revision-20261117（2fd2d0a）已准备并启动expert_budget_comparison固定6请求，对知识、监控、工单三个开发实际输入分别比较16384/max和8192/low，原8192/max结果复用；没有执行工具或完整任务重试。actual_user_instruction.json绑定的是最新用户实际指令及明确本地解释，不冒充旧九项批准，也不冒充新弹窗确认。后续先完成实际结果和语义核验，再绑定选定专家配置及后续正常基线；第7步后停止边界仍有效。

最新：专家预算开发比较6次实际完成（114629tokens），两种设置均3/3下一回复独立可接受，按预先规则选择16384/max。DeepSeek先3次在歧义校准停止，用户call_808a50b818b149098eea1c551f9f49c7批准例外后再8次完成，累计11（1733＋125918tokens），原失败不重判、实际候选不重审；真实批准及作废推断授权均保留。传输适配21项通过，旧选择源有相同SHA快照保留，expert_budget_selection_v2.json绑定专家900秒等待／协调者300秒，不重试。新基线base9_budget_revision已启动，源工作区expert-budget-revision，核心136f50e、记录6908271；新请求总限1070，加旧10仍不超过1080。当前不得重开旧base9或新execute；先查started、日志、账本和case结果。数据仍1449／1198，未SFT。第7步结案尚未完成。

最新用户要求多项失败即停止分析改进：base9_budget_revision现已暂停，2个完整策略失败、第三项用户中断、6未启动，31请求438552已知tokens、未知0／在途0；STOP保留。BASELINE_STRATEGY_PAUSE_ANALYSIS_20261117.json绑定37份实际来源，当前专家length为0，主要是协调者重复检索／起草误填执行ID／请求专家批准／无关字段。当前本地改进工作区AssetOpsBench-coordinator-contract-revision-20261117、分支industrial/coordinator-contract-revision-20261117、0a0abef。24个此前未使用的训练侧状态（12开发／12确认），固定chinese、contract_only、contract_navigation三版，仅本地原始4B；至多60请求、不使用dev9输入调参、不更新权重。17项呈现／状态保全离线检查通过。诊断匹配不能替代语义或完整闭环，尚未允许恢复基线。后续新批次必须事先固定连续两项失败或同类阻塞的停止规则；不追求改分得高通过率，第7步后不SFT的边界仍在。
