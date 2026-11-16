# 有限增量执行结果（2026-11-14）

最小方案与停止条件见 [RESET_MINIMAL_PLAN_20261114.md](RESET_MINIMAL_PLAN_20261114.md)。

最终有限增量核验结果：1232条官方Qwen3-4B/Verl格式审计通过，最大prompt43865、完整样本43933，4096输出预留无截断，监督仅动作/EOS/官方换行；1232全量和1231奇数尾批的连续/跨进程恢复均通过。独立审阅25次实际341086 tokens，全部HTTP200结算，unknown0/inflight0。新候选`data_card.json`明确为`verified_increment_overall_acceptance_incomplete`、`accepted_for_sft=false`，没有绕过旧签卡器的全覆盖门禁；`acceptance_result.json`分别列出已通过与未接受项。按本次有界执行包停止，不留后台教师/评测接续。
