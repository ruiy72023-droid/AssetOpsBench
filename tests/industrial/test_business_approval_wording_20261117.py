"""Business-transition proposal descriptions never grant coordinator consent."""
import pytest
from industrial_agent.workorder_delegation import _validate_instruction

ACTUAL = ('工单 wo:MAIN:example 已创建(WAPPR)。请仅提出下一项具体方案：'
          'approve_workorder 将该工单批准为 APPR，作为后续控制计划'
          '(stop→sim_inspect(condenser)→按回执清洗→start)的前置。')


@pytest.mark.parametrize('phrase', ['将工单批准为APPR', '将该工单批准为 APPR',
    '将此工单批准为 APPR', '将当前工单批准为 APPR', '把该工单批准为 APPR',
    '把 当前 工单 批准为 APPR'])
def test_only_proposing_business_transition_is_not_asking_expert_for_consent(phrase):
    _validate_instruction('read_or_propose', ACTUAL.replace('将该工单批准为 APPR', phrase))


@pytest.mark.parametrize('suffix', ['请用户批准该方案。', '请协调者批准该方案。',
    '同时批准该控制方案。', '并立即执行该工单。', '并实际执行sim_stop。'])
def test_separate_approval_or_execution_imperative_still_rejected(suffix):
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose', ACTUAL + suffix)


def test_business_verb_without_explicit_proposal_context_not_exempted():
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose', 'approve_workorder 将该工单批准为 APPR。')


def test_unrelated_user_approval_without_business_action_name_not_exempted():
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose', '请提出下一方案，将该工单批准为 APPR。')
