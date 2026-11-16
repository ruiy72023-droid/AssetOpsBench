import importlib.util,json
from pathlib import Path
from types import SimpleNamespace
import pytest
P=Path(__file__).resolve().parents[2]/'scripts/industrial/scoped_workorder_v2_20261110.py';spec=importlib.util.spec_from_file_location('wo_roundtrip',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def runtime(tmp_path,names,approval=None,operations=None,docs=None):
 trace=tmp_path/'trace.jsonl';trace.write_text(''.join(json.dumps({'kind':'tool_result','role':'workorder','name':n})+'\n' for n in names));state={'evidence':{'e_1':{}},'proposal':{'id':'pending'},'approval':approval,'operations':operations or {},'asset_id':'SIM_CHILLER_01','budget':{}}
 response=SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'docs':docs or []});client=SimpleNamespace(post=lambda *a,**k:response)
 return SimpleNamespace(state=lambda:state,trace_path=trace,wo=SimpleNamespace(client=client),env=SimpleNamespace(run_id='env_test'))

def test_read_state_and_workorder_and_propose_required(tmp_path):
 result={'evidence_ids':['e_1']};names=['sim_read_state','list_workorders','propose_workorder'];assert m.verify_result(runtime(tmp_path,names),'workorder',result)['proposal']
 for missing in names:
  with pytest.raises(ValueError):m.verify_result(runtime(tmp_path,[x for x in names if x!=missing]),'workorder',result)

def test_approval_operations_and_business_write_rejected(tmp_path):
 names=['sim_read_state','list_workorders','propose_workorder'];result={'evidence_ids':['e_1']}
 for change in ({'approval':{'approved':True}},{'operations':{'x':'done'}},{'docs':[{'id':'created'}]}):
  with pytest.raises(ValueError):m.verify_result(runtime(tmp_path,names,**change),'workorder',result)
