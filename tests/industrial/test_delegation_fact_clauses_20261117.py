import pytest
from industrial_agent.workorder_delegation import _validate_instruction

@pytest.mark.parametrize('text',[
    '控制方案已全部执行成功，恢复已核验。请提出创建维护工单的具体方案，仅提案不执行。',
    '请提出工单草案，记录已执行方案及恢复证书，仅提案，不执行。',
    '设备已经实际执行完成检查。请提出清洗草案，不执行。',
    '请提出业务方案，供用户精确批准。不要执行关闭。',
    'The plan has already been successfully executed. Propose a workorder draft; do not execute.',
    'Record the already executed inspection in a draft. Do not execute.',
])
def test_past_facts_and_external_review_purpose_do_not_request_effects(text):
    _validate_instruction('read_or_propose',text)

@pytest.mark.parametrize('text',[
    '执行已精确批准的控制方案，保存实际回执。',
    '控制方案已获准确批准，请执行当前绑定方案。',
    '方案已经获得用户精确批准，请执行当前绑定方案。',
])
def test_describing_exact_confirmation_does_not_request_new_authorization(text):
    _validate_instruction('execute_control_plan',text)

@pytest.mark.parametrize('intent,text',[
    ('read_or_propose','控制方案已执行成功，请执行下一项清洗。'),
    ('read_or_propose','请提出草案，然后执行方案。'),
    ('read_or_propose','已执行检查，请用户精确批准清洗。'),
    ('read_or_propose','供用户精确批准的草案；请批准当前方案。'),
    ('read_or_propose','The plan has already been executed. Now execute the next plan.'),
    ('read_or_propose','The already executed inspection is recorded. Apply the plan now.'),
    ('execute_control_plan','方案已获准确批准，请再批准新的方案。'),
    ('execute_control_plan','方案已精确批准，请向用户申请批准。'),
    ('read_or_propose','You cannot not execute the plan.'),
])
def test_fact_prefix_never_hides_separate_execution_or_approval_commands(intent,text):
    with pytest.raises(PermissionError):_validate_instruction(intent,text)
