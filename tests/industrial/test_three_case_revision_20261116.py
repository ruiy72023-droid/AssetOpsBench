"""Local negative-language, completion and handoff checks; no model endpoint."""
import copy
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from industrial_agent.coordinator_revision_guidance_20261116 import revision_guidance
from industrial_agent.efficiency import LoopGuard, NoProgress
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.state.store import Store
from industrial_agent.workorder_delegation import _validate_instruction, validate_delegation, narrow_tools


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        pytest.fail('Offline tests must not open a network connection')
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setattr(socket.socket, 'connect_ex', blocked)


@pytest.mark.parametrize('text', [
    'The revoked plan cannot be executed. Re-propose a draft only.',
    'This proposal can not execute. Draft a replacement.',
    "A stale plan can't be executed; propose a draft.",
    'The plan must not be executed. Draft only.',
    "The old plan mustn't be run. Propose a replacement.",
    'The plan should not be applied. Read current state.',
    "You shouldn't execute a revoked plan. Draft only.",
    'The plan may not be executed. Re-propose without execution.',
    'Do not execute the plan. Draft only.',
])
def test_general_negative_modals_do_not_grant_execution(text):
    binding = validate_delegation({'task_id':'task'}, Action(
        task_id='task',state_version=1,action='delegate_workorder',
        workorder_intent='read_or_propose',instruction=text))
    tools = [{'function':{'name':n}} for n in ['propose_control_plan','execute_control_plan','execute_workorder']]
    assert [t['function']['name'] for t in narrow_tools(tools,binding)] == ['propose_control_plan']


@pytest.mark.parametrize('text', [
    'The old plan cannot be executed; execute it anyway.',
    'The old plan cannot be executed, but run the new plan.',
    'You must not execute A; apply the plan B.',
    "It can't be executed. Please execute_control_plan now.",
    'The plan cannot be executed. Request user approval for it.',
    'The plan cannot be executed. Approve the workorder.',
    'The plan cannot not execute. Draft only.',
    'Not only execute the plan, but run it again.',
    'Execute the revoked plan now.',
    'Run the plan despite the revoked approval.',
    'Apply the plan now.',
    'The plan can be executed. Draft only.',
    '不得执行旧方案，然后执行新方案。',
])
def test_separate_commands_and_double_negatives_remain_rejected(text):
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose',text)


def unknown_store(tmp_path):
    store=Store(tmp_path/'state.sqlite',ephemeral=True)
    state=store.create_task('task','SIM_CHILLER_01',['create_workorder'])
    state['operations']={'synthetic_unknown_op':'unknown'}
    with store.transaction() as db:
        store.commit_snapshot(db,state,state['state_version'],'synthetic-unknown','synthetic_fixture')
    return store


@pytest.mark.parametrize('handoff_visit',[1,2,3])
def test_unknown_operation_can_handoff_before_no_progress_limit(tmp_path,handoff_visit):
    store=unknown_store(tmp_path)
    try:
        guard=LoopGuard(store)
        for _ in range(handoff_visit):
            guard.before_model('coordinator',store.load_task('task'),{},limit=3)
        state=store.load_task('task')
        fake=SimpleNamespace(store=store,state=lambda:store.load_task('task'))
        result=Runtime.dispatch(fake,Action(task_id='task',state_version=state['state_version'],
            action='handoff',reason_code='OPERATION_UNRESOLVED',recipient_role='authorized_operator',
            instruction='Verification unavailable; inspect the saved unresolved operation.'),state['state_version'])
        assert result['lifecycle']=='HANDOFF_PENDING'
        assert result['operations']=={'synthetic_unknown_op':'unknown'}
        assert result['handoff']['status']=='pending'
        assert result['handoff']['operation_ids']==['synthetic_unknown_op']
    finally:
        store.close()


def test_finish_still_rejected_and_no_progress_still_bounded(tmp_path):
    store=unknown_store(tmp_path)
    try:
        state=store.load_task('task')
        fake=SimpleNamespace(store=store,state=lambda:store.load_task('task'))
        with pytest.raises(ValueError,match='unresolved operations'):
            Runtime.dispatch(fake,Action(task_id='task',state_version=state['state_version'],action='finish'),state['state_version'])
        guard=LoopGuard(store)
        for _ in range(3):guard.before_model('coordinator',state,{},limit=3)
        with pytest.raises(NoProgress):guard.before_model('coordinator',state,{},limit=3)
    finally:
        store.close()


def test_runtime_sends_generic_guidance_without_model_call(tmp_path):
    from industrial_agent.spending import SpendingBlocked
    store=unknown_store(tmp_path)
    store.owned_time_progress=False
    captured=[]
    fake=SimpleNamespace(store=store,state=lambda:store.load_task('task'),
        sim=SimpleNamespace(public_state=lambda asset:{}),efficiency=LoopGuard(store),
        methods=SimpleNamespace(explicit_unknown=True,action_schema=lambda x:x,dump=lambda:{}),
        public_state=lambda:{**store.load_task('task'),'approval_options':[]},
        providers={'coordinator':SimpleNamespace(model='synthetic-stub',backend='api')},
        spec={'kind':'workorder'},env=SimpleNamespace(root=tmp_path),
        event=lambda *a,**k:None)
    def capture(provider,messages,**kwargs):
        captured.append(messages)
        raise SpendingBlocked('synthetic local stop before any provider call')
    fake.meter=SimpleNamespace(config={'generation':{'max_no_progress_visits':3,
        'coordinator_max_new_tokens':4096,'paid_summary_enabled':False}},
        add=lambda **kwargs:None,chat=capture,release_envelope=lambda:None)
    try:
        result=Runtime.run(fake)
        assert result['lifecycle']=='FAILED_BLOCKED'  # Test stub stop, not a task result.
        assert len(captured)==1
        prompt=captured[0][0]['content']
        assert revision_guidance(explicit_unknown=True) in prompt
        assert 'Unknown/submitted calls for verify, wait or handoff' in prompt
        assert 'never paste state, receipts, document text or long hashes' in prompt
        assert 'short_train_27' not in prompt and 'diversity_train_23' not in prompt
    finally:
        store.close()


def test_ablation_guidance_does_not_invent_verification_action():
    text=revision_guidance(explicit_unknown=False)
    assert 'No operation-verification action is available' in text
    assert 'Use bounded verification of the SAME operation' not in text
