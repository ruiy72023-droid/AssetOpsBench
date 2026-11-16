import importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'));P=ROOT/'scripts/industrial/local_workorder_guard_diagnostic_20261110.py';spec=importlib.util.spec_from_file_location('guard_diag',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def test_real_states_rebuild_exact_unchanged_user_inputs():
 for name,r in m.prior.saved().items():
  b=m.request(r['messages']);assert b['messages'][1]==r['messages'][1];assert 'workorder_intent' in b['messages'][0]['content']

def test_missing_mode_or_unapproved_execute_are_rejected():
 row=m.prior.saved()['none'];b=m.request(row['messages']);r={'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'task_id':'task','state_version':2,'action':'delegate_workorder','instruction':'execute','workorder_intent':'execute_control_plan','proposal_id':'control_plan'})}}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}};v=m.inspect(r,b);assert v['structure_valid'] and v['guard']=='rejected'
 r['choices'][0]['message']['content']=json.dumps({'task_id':'task','state_version':2,'action':'delegate_workorder'});v=m.inspect(r,b);assert not v['structure_valid']
