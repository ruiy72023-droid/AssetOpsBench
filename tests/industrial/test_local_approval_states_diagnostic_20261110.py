import importlib.util,json
from pathlib import Path
P=Path(__file__).resolve().parents[2]/'scripts/industrial/local_approval_states_diagnostic_20261110.py';s=importlib.util.spec_from_file_location('approval_diag',P);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

def test_state_pairs_are_distinct_and_source_matched():
 cases=m.saved();assert len(cases)==5
 assert cases['workorder_pending']['source_path']==cases['workorder_approved']['source_path']
 assert cases['control_pending']['source_path']==cases['control_approved']['source_path']

def test_variants_only_change_system_guidance():
 for x in m.saved().values():
  a=m.request(x['messages'],'original');b=m.request(x['messages'],'guided');assert a['messages'][1:]==b['messages'][1:] and b['messages'][0]['content']==a['messages'][0]['content']+m.GUIDANCE

def test_action_identity_and_structural_validation():
 x=m.saved()['none']['messages'];r={'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'task_id':'task','state_version':2,'action':'delegate_knowledge','instruction':'read manual'})}}]};assert m.validate(r,x)['structural_valid']
 r['choices'][0]['message']['content']=json.dumps({'task_id':'task','state_version':3,'action':'delegate_knowledge'});assert not m.validate(r,x)['structural_valid']
