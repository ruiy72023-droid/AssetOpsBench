"""Regression for actual v5 failures and destructive multi-proposal delegation."""
import copy
import json
from pathlib import Path

import pytest

from industrial_agent.workorder_delegation import _validate_instruction
from .test_recovery_repairs import runtime


@pytest.mark.parametrize('text', [
    '请提出下一项具体提案：approve_workorder 将工单批准为 APPR，勿执行其他写操作。',
    '按当前工单 rev 重新起草 approve_workorder 提案，随后start提案需等批准后按新rev刷新。',
    'Re-propose start_workorder at current rev so it can be approved and executed before the close proposal. Do not execute.',
    'Create a maintenance workorder proposal for SIM_CHILLER_01. Draft one concrete create_workorder proposal for user approval; do not execute or approve.',
    '为SIM_CHILLER_01提出创建维护工单的具体提案，交用户批准。',
])
def test_actual_business_and_future_descriptions_are_not_expert_authorization(text):
    _validate_instruction('read_or_propose', text)


@pytest.mark.parametrize('text', [
    '请提出 approve_workorder 将工单批准为 APPR，然后请用户批准当前提案。',
    '起草 approve_workorder 将工单批准为 APPR，然后执行。',
    '需等批准后；请你批准方案。',
    'Re-propose so it can be approved and executed before close; execute it now.',
    '请将工单批准为 APPR。',
    'Draft a proposal; do not execute or approve; approve it now.',
    '提出提案，交用户批准，然后执行。',
])
def test_business_description_does_not_hide_independent_imperatives(text):
    with pytest.raises(PermissionError):
        _validate_instruction('read_or_propose', text)


def test_future_workorder_transition_cannot_replace_current_proposal(runtime):
    r = runtime
    r.meter.config['generation']['workorder_proposal_policy'] = 'one_next_transition_v1'
    state = r.state()
    r.store.update_task('task', state['state_version'], event_id='enable_wo_test', permissions=['create_workorder', 'approve_workorder', 'start_workorder'])
    p = r.execute_tool('workorder', 'propose_workorder', {'action':'create_workorder', 'arguments':{'site_id':'MAIN','description':'next transition test'}})['proposal']
    from industrial_agent.schemas import Action
    state=r.state();r.dispatch(Action(task_id='task',state_version=state['state_version'],action='request_approval',proposal_id=p['id']),state['state_version'])
    r.approve_pending()
    target=r.execute_tool('workorder','execute_workorder',{'proposal_id':p['id']})['target_id']
    current=r.execute_tool('workorder','propose_workorder',{'action':'approve_workorder','arguments':{},'target_id':target})['proposal']
    with pytest.raises(ValueError,match='next transition'):
        r.execute_tool('workorder','propose_workorder',{'action':'start_workorder','arguments':{},'target_id':target})
    assert r.state()['proposal']==current
    assert r.wo.read(target)['status']=='WAPPR'


def test_second_model_proposal_is_rejected_before_overwriting_first(runtime):
    r=runtime;r.meter.config['generation']['workorder_proposal_policy']='one_next_transition_v1'
    state=r.state();r.store.update_task('task',state['state_version'],event_id='enable_create',permissions=['create_workorder'])
    class Backend:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=8192
        def __init__(self):self.calls=0;self.trace=r.env.root/'one_proposal.scripted.jsonl';self.seen=[]
        def chat(self,messages,**kwargs):
            self.calls+=1;self.seen.append(copy.deepcopy(messages))
            if self.calls==1:
                calls=[{'id':'first','type':'function','function':{'name':'propose_workorder','arguments':json.dumps({'action':'create_workorder','arguments':{'site_id':'MAIN','description':description}})}} for description in ['first canonical proposal','replacement must not overwrite']]
                calls[1]['id']='second'
            else:
                assert 'One canonical proposal' in messages[-1]['content']
                calls=[{'id':'final','type':'function','function':{'name':'submit_expert_result','arguments':json.dumps({'asset_id':'SIM_CHILLER_01','summary':'First canonical proposal remains pending external approval.'})}}]
            return {'role':'assistant','content':None,'tool_calls':calls},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    backend=Backend();r.providers['workorder']=backend
    r.expert('workorder','Propose one concrete workorder; no execution.')
    assert backend.calls==2
    assert r.state()['proposal']['payload']['arguments']['description']=='first canonical proposal'
    assert not r.state()['operations']
    rows=list(map(json.loads,r.trace_path.read_text().splitlines()))
    assert sum(row['kind']=='tool_request' and row.get('name')=='propose_workorder' for row in rows)==1
