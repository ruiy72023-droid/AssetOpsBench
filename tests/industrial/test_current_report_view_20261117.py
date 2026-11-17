import copy
import json
import sqlite3
from types import SimpleNamespace
import pytest
from industrial_agent.current_report_view_20261117 import partition, restore, report_versions
from industrial_agent.normal_prompt_20261117 import NormalRuntime
from industrial_agent.state.store import digest

@pytest.mark.parametrize('status,revoked', [('already_approved',False),('ready_for_approval',False),('stale',False),('stale',True)])
def test_history_is_not_current_approval_and_all_sources_remain_reconstructible(status,revoked):
    view={'task_id':'task','state_version':9,'approval_options':[{'status':status}],
          'approval':{'proposal_id':'p','revoked':revoked},
          'expert_results':{'workorder':{'summary':'Awaiting approval; nothing executed.',
                             'gaps':['等待批准'],'evidence_ids':['e1']}}}
    before=copy.deepcopy(view);p=partition(view)
    assert 'summary' not in p['current_state']['expert_results']['workorder']
    assert 'gaps' not in p['current_state']['expert_results']['workorder']
    assert p['historical_expert_reports']['workorder']['summary']==view['expert_results']['workorder']['summary']
    assert p['current_state']['approval']==view['approval']
    assert p['current_state']['approval_options']==view['approval_options']
    assert restore(p)==view==before
    assert p['historical_expert_reports']['workorder']['version_status']=='unknown'

def test_actual_runtime_hook_uses_recorded_report_version_and_current_approval():
    db=sqlite3.connect(':memory:');db.execute('create table task_events(seq integer,state_version integer,payload_json text,task_id text)')
    raw={'summary':'等待批准','gaps':['not executed'],'evidence_ids':[]}
    for i in (2,3,4):
        db.execute('insert into task_events values(?,?,?,?)',(i,i,json.dumps({'snapshot':{'expert_results':{'workorder':raw},'approval':None if i<4 else {'id':'a'}}}),'task'))
    rt=object.__new__(NormalRuntime);rt.prompt_variant='chinese';rt.store=SimpleNamespace(connection=db)
    view={'task_id':'task','state_version':4,'approval':{'id':'a'},'expert_results':{'workorder':{**raw,'full_result_ref':{'result_hash':digest(raw)}}}}
    schema={'all_actions':['request_approval','finish','delegate_workorder']}
    result=rt.coordinator_messages([],view,schema);payload=json.loads(result[-1]['content'])
    assert payload['historical_expert_reports']['workorder']['recorded_at_state_version']==2
    assert payload['current_state']['approval']=={'id':'a'} and 'summary' not in payload['current_state']['expert_results']['workorder']
    assert restore(payload)==view and json.dumps(schema,ensure_ascii=False) in result[0]['content']
    db.close()


def test_full_saved_result_read_keeps_historical_identity_and_is_lossless():
    view={'task_id':'task','state_version':7,'approval':{'id':'current'},
          'expert_results':{},'context_supplement':{'source':'saved_actual_expert_result',
          'expert_role':'workorder','field':'summary','content':'Awaiting approval','result_hash':'saved'}}
    p=partition(view)
    assert 'context_supplement' not in p['current_state']
    assert p['historical_expert_result_read']==view['context_supplement']
    assert restore(p)==view


def test_historical_context_does_not_claim_a_future_report_reinstallation():
    db=sqlite3.connect(':memory:')
    db.execute('create table task_events(seq integer,state_version integer,payload_json text,task_id text)')
    raw={'summary':'历史报告','gaps':[]}
    for version, result in ((2,raw),(8,{'summary':'其他报告'}),(12,raw)):
        db.execute('insert into task_events values(?,?,?,?)',(version,version,
            json.dumps({'snapshot':{'expert_results':{'workorder':result}}}),'task'))
    view={'task_id':'task','state_version':4,'expert_results':{'workorder':{
        **raw,'full_result_ref':{'result_hash':digest(raw)}}}}
    assert report_versions(SimpleNamespace(connection=db),view)=={'workorder':2}
    db.close()
