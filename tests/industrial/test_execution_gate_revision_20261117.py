import copy
import importlib.util
import json
from pathlib import Path
import sys
import pytest
from industrial_agent.evaluation_pause_policy_20261117 import apply_execution_boundary, decide
from industrial_agent.expert_context import compact_json_messages, intern_messages, semantic_messages

@pytest.mark.parametrize('error,interrupted', [('operator stop requested before next API reservation',True),('pilot input bytes exceeded',False),('role or task scope mismatch',False)])
def test_real_runtime_boundary_with_no_outer_error_stops_campaign(error, interrupted):
    result={'task_id':'task','success':False,'error':None,'inflight':0,'stop_reasons':[],'checks':{'restored':False}}
    original=copy.deepcopy(result);outcome={'error_kind':'SpendingBlocked','error':error}
    corrected=apply_execution_boundary(result,outcome)
    assert corrected['stop_reasons'] and corrected['interrupted']==interrupted
    assert result==original and corrected['success'] is False and corrected['checks']==result['checks']
    prior={'result':dict(result,task_id='prior'),'outcome':{'error_kind':'NoProgress'}}
    assert not decide([prior,{'result':result,'outcome':outcome}])['pause']
    root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root/'scripts/industrial'))
    spec=importlib.util.spec_from_file_location('driver',root/'scripts/industrial/run_normal_primary_20261117.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert module.apply_execution_boundary(result,outcome)==corrected
    records=[]
    assert module.next_campaign_step(records,result,outcome)=={'stop':True,'pause':False}
    assert records==[]  # No second task and no quality failure attributed to this stop.

def test_compaction_preserves_literals_reserved_keys_native_calls_and_order():
    source={'evidence':{'__industrial_context_ref_v1__':'literal','original':'A  B\n  C','nested_json_text':'{ "keep":  1 }'},'approval':{'revoked':True,'hash':'exact'}}
    messages=[{'role':'system','content':'instructions'}, {'role':'user','content':json.dumps(source,indent=2)},
              {'role':'assistant','tool_calls':[{'id':'id','function':{'arguments':'{ "id": "exact" }'}}]},
              {'role':'tool','tool_call_id':'id','content':json.dumps({'receipt':'source  text'},indent=2)},
              {'role':'tool','content':'not JSON  keep  whitespace'}]
    before=copy.deepcopy(messages);wire,stats=intern_messages(messages)
    assert semantic_messages(wire)==semantic_messages(messages) and messages==before
    assert wire[2]==messages[2] and wire[-1]==messages[-1]
    assert json.loads(wire[1]['content'])==source
    assert stats['json_whitespace_compaction_bytes']>0


def test_blocked_input_saved_before_credentials_reservation_or_http(tmp_path,monkeypatch):
    root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root/'scripts/industrial'))
    import run_glm_accounting_only_20261114 as provider
    from industrial_agent.spending import SpendingBlocked
    def forbidden(*a,**kw):raise AssertionError('gate must run before external setup')
    monkeypatch.setattr(provider,'credential',forbidden)
    monkeypatch.setattr(provider,'_reserve_controlled',forbidden)
    trace=tmp_path/'workorder.api.jsonl'
    plan={'role_max_tokens':{'expert':16},'operator_stop_path':str(tmp_path/'STOP'),
          'task_scope':'scope','max_input_bytes':1}
    backend=provider.ScopedProvider('workorder',trace,{},plan,tmp_path)
    with pytest.raises(SpendingBlocked,match='pilot input bytes exceeded'):
        backend.chat([{'role':'user','content':'exact  text'}],_purpose='expert_workorder',_task_scope='scope')
    e=json.loads(trace.read_text())
    assert e['kind']=='input_gate_blocked' and e['payload']['messages'][0]['content']=='exact  text'
    assert e['request_sent'] is False and e['reservation_created'] is False
    assert backend.calls==0 and backend.last_request_sent is False


def test_settled_model_output_cap_remains_quality_failure_at_runtime_boundary():
    result={'task_id':'cap','success':False,'error':None,'inflight':0,'stop_reasons':[],
            'known_output_length_quality_failure':True}
    outcome={'error_kind':'SpendingBlocked','error':'bounded pilot stops on model error'}
    corrected=apply_execution_boundary(result,outcome)
    assert corrected['stop_reasons']==[] and not corrected.get('interrupted')
    previous={'result':dict(result,task_id='prior'),'outcome':{'error_kind':'NoProgress'}}
    assert decide([previous,{'result':result,'outcome':outcome}])['pause']
