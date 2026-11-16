import importlib.util,json
from pathlib import Path
P=Path(__file__).resolve().parents[2]/'scripts/industrial/local_action_prompt_diagnostic_20261110.py';spec=importlib.util.spec_from_file_location('local_action_diagnostic',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def test_variants_preserve_state_and_runtime_schema():
 original=m.recorded();variants=m.variants(original);assert variants['original']==original;assert variants['clear']['messages'][1]==original['messages'][1];assert variants['clear']['max_tokens']==512;assert m.action_schema(variants['clear'])==m.action_schema(original)

def test_old_actual_invalid_and_real_valid_fixture():
 original=m.recorded();schema=m.action_schema(original);data={'choices':[{'finish_reason':'stop','message':{'content':'{"action":"delegate_knowledge","recipient_role":"knowledge"}'}}]};assert not m.inspect(data,schema)['valid']
 data['choices'][0]['message']['content']=json.dumps({'task_id':'task','state_version':2,'action':'delegate_knowledge','instruction':'inspect documents'});assert m.inspect(data,schema)['valid']
 data['choices'][0]['finish_reason']='length';assert not m.inspect(data,schema)['valid']
