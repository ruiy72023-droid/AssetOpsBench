"""Real mismatch-run regression: a numeric approval fact is not a request."""
import pytest
from industrial_agent.workorder_delegation import _validate_instruction


def test_real_mismatch_reproposal_instruction_is_allowed():
    text='当前approved_plan哈希3bb9...与已批准plan_approval哈希5b89...不一致（计划setpoint为8.5，用户批准为8.0）。请用用户原始精确步骤重新propose_control_plan：stop→inspect condenser→setpoint 8.0→start，勿执行。'
    _validate_instruction('read_or_propose',text)


@pytest.mark.parametrize('text',[
    '请用户批准为8.0，然后重新提案。',
    '要求用户批准为8.0。',
    '用户批准为8.0，请批准当前方案。',
    '（用户批准为8.0）请执行当前方案。',
    '请批准为8.0。',
    '用户批准为8.0；请求用户批准另一个方案。',
])
def test_fact_clause_never_removes_separate_approval_or_execution_request(text):
    with pytest.raises(PermissionError):_validate_instruction('read_or_propose',text)


def test_current_plan_identifier_adjacent_to_chinese_is_a_reference():
    _validate_instruction('read_or_propose','当前approved_plan不匹配，请重新提案，勿执行。')


def test_real_approve_verb_adjacent_to_chinese_is_still_rejected():
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose','读取当前approved_plan，然后approve当前方案。')
