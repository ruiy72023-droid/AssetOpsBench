import copy,importlib.util,json
from pathlib import Path
import pytest,jsonschema
from industrial_agent.runtime import EXPERT_PROMPT,TOOLS
from industrial_agent.schemas import ExpertResult
P=Path(__file__).resolve().parents[2]/'scripts/industrial/scoped_knowledge_blind_20261110.py'
spec=importlib.util.spec_from_file_location('blind_expert',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def fixture():
 return ([{'role':'system','content':EXPERT_PROMPT.format(role='knowledge',step_budget=8,schema=json.dumps(ExpertResult.model_json_schema()))},{'role':'user','content':'读取手册，引用证据。'}],{'tools':copy.deepcopy(TOOLS['knowledge']),'tool_choice':'auto'})

def test_schema_codes_hidden_and_result_still_valid():
 messages,opts=fixture();original=copy.deepcopy((messages,opts));mm,oo=m.blind_knowledge_request(messages,opts);text=json.dumps([mm,oo]);assert all(code not in text for code in m.BLINDED_CODES);assert (messages,opts)==original
 final=next(x['function']['parameters'] for x in oo['tools'] if x['function']['name']=='submit_expert_result');assert 'verification_code' not in final['$defs']['Hypothesis']['properties'];sample={'asset_id':'x','summary':'根因未确认','evidence_ids':['e_1'],'hypotheses':[{'id':'H1','claim':'candidate','status':'candidate'}]};jsonschema.validate(sample,final);assert ExpertResult.model_validate(sample).hypotheses[0].verification_code is None

def test_code_in_later_tool_result_stops_before_request():
 messages,opts=fixture();messages.append({'role':'tool','content':'SYN_CONDENSER_FOULING','tool_call_id':'t'})
 with pytest.raises(m.SpendingBlocked,match='inspection code'):m.blind_knowledge_request(messages,opts)

def test_unknown_system_prompt_fails_closed():
 messages,opts=fixture();messages[0]['content']='other'
 with pytest.raises(m.SpendingBlocked,match='prompt'):m.blind_knowledge_request(messages,opts)

def test_schema_does_not_allow_injected_code():
 messages,opts=fixture();_,oo=m.blind_knowledge_request(messages,opts);schema=next(x['function']['parameters'] for x in oo['tools'] if x['function']['name']=='submit_expert_result');sample={'asset_id':'x','summary':'根因未确认','hypotheses':[{'id':'H1','claim':'candidate','verification_code':'SYN_CONDENSER_FOULING'}]}
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate(sample,schema)
