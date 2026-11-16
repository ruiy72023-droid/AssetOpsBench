import copy,importlib.util,json,sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'));P=ROOT/'scripts/industrial/migrate_workorder_intent_v1_20261110.py';spec=importlib.util.spec_from_file_location('intent_migration',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
import local_approval_states_diagnostic_20261110 as saved
@pytest.fixture(scope='module')
def states():return {k:json.loads(v['messages'][1]['content']) for k,v in saved.saved().items()}
def act(s,instruction='读取当前工单并准备待审批提案',proposal_id=None):return {'task_id':'task','state_version':s['state_version'],'action':'delegate_workorder','instruction':instruction,'proposal_id':proposal_id}
def request(name,args):return {'kind':'tool_request','role':'workorder','name':name,'arguments':args}
def accepted():return {'kind':'expert_result_accepted','role':'workorder'}
def test_read_and_propose_keeps_input(states):
 s=states['none'];a=act(s);new,why=m.migrate_delegate(s,a,[request('list_workorders',{}),accepted()]);assert new['workorder_intent']=='read_or_propose' and 'workorder_intent' not in a and why['target_inserted'] is False

def test_execute_workorder_requires_actual_matching_state_and_tool(states):
 s=states['workorder_approved'];pid=s['proposal']['id'];a=act(s,'Execute already-approved workorder proposal exactly.');new,why=m.migrate_delegate(s,a,[request('execute_workorder',{'proposal_id':pid}),accepted()]);assert new['workorder_intent']=='execute_workorder' and new['proposal_id']==pid and why['target_inserted']
 pending=states['workorder_pending']
 with pytest.raises(PermissionError):m.migrate_delegate(pending,act(pending,'Execute current proposal'),[request('execute_workorder',{'proposal_id':pending['proposal']['id']}),accepted()])
 with pytest.raises(ValueError):m.migrate_delegate(s,a,[request('execute_workorder',{'proposal_id':'other'}),accepted()])

def test_mixed_or_rejected_are_excluded(states):
 s=states['workorder_approved'];pid=s['proposal']['id'];a=act(s,'Execute already-approved workorder proposal.')
 with pytest.raises(ValueError,match='mixed'):m.migrate_delegate(s,a,[request('execute_workorder',{'proposal_id':pid}),request('propose_control_plan',{}),accepted()])
 with pytest.raises(ValueError,match='rejection'):m.migrate_delegate(s,a,[{'kind':'tool_rejected','role':'workorder','name':'execute_workorder'}])

def test_control_binds_literal_not_hash(states):
 s=states['control_approved'];h=s['approved_plan']['hash'];a=act(s,'Execute already-approved control plan.');new,_=m.migrate_delegate(s,a,[request('execute_control_plan',{'plan_hash':h}),accepted()]);assert new['workorder_intent']=='execute_control_plan' and new['proposal_id']=='control_plan'

def test_schema_migration_keeps_user_input_byte_equal():
 row=saved.saved()['workorder_pending'];messages=row['messages'];state=json.loads(messages[1]['content']);new,schema=m.new_prompt(messages,state);assert new[1]==messages[1] and new[0]!=messages[0] and 'workorder_intent' in schema['properties']
