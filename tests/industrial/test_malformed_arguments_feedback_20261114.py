"""Real malformed-argument regression; no execution, repair or budget escape."""
import copy
import json
from pathlib import Path

import pytest

from industrial_agent.efficiency import NoProgress
from industrial_agent.provider import decode
from .test_recovery_repairs import runtime

ROOT=Path(__file__).resolve().parents[2]
RESPONSE=ROOT/'artifacts/industrial/data_diversity_revision_20261113/teacher_pilot_v4_20261114/case_01/18c8ac4aa2f449b4b106eaf4952935b0_response.json'


def test_real_invalid_arguments_remain_strict_by_default_and_unmodified_when_deferred():
    data=json.loads(RESPONSE.read_text())['data'];before=copy.deepcopy(data)
    with pytest.raises(json.JSONDecodeError):decode(data)
    message,usage=decode(data,validate_tool_arguments=False)
    assert message==data['choices'][0]['message'] and data==before
    assert usage['total_tokens']==11215
    with pytest.raises(json.JSONDecodeError):json.loads(message['tool_calls'][0]['function']['arguments'])


@pytest.mark.parametrize('change',['duplicate_id','missing_name','non_string_arguments','incomplete_finish'])
def test_deferral_never_bypasses_envelope_checks(change):
    data=json.loads(RESPONSE.read_text())['data'];c=data['choices'][0];call=c['message']['tool_calls'][0]
    if change=='duplicate_id':c['message']['tool_calls'].append(copy.deepcopy(call))
    if change=='missing_name':call['function']['name']=''
    if change=='non_string_arguments':call['function']['arguments']={}
    if change=='incomplete_finish':c['finish_reason']='length'
    with pytest.raises(ValueError):decode(data,validate_tool_arguments=False)


class Responses:
    backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=8192
    def __init__(self,r,repeat):self.trace=r.env.root/'malformed.scripted.jsonl';self.calls=0;self.repeat=repeat;self.messages=[]
    def chat(self,messages,**kwargs):
        self.calls+=1;self.messages.append(copy.deepcopy(messages))
        if self.calls==1 or self.repeat:
            msg={'role':'assistant','content':None,'tool_calls':[{'id':'bad_call','type':'function','function':{'name':'submit_expert_result','arguments':'{"asset_id":"SIM_CHILLER_01"}, {"extra":true}'}}]}
        else:
            feedback=messages[-1]
            assert feedback['role']=='tool' and feedback['tool_call_id']=='bad_call'
            assert 'JSONDecodeError' in feedback['content'] and 'execution_not_confirmed' in feedback['content']
            assert messages[-2]['tool_calls'][0]['function']['arguments']=='{"asset_id":"SIM_CHILLER_01"}, {"extra":true}'
            msg={'role':'assistant','content':None,'tool_calls':[{'id':'good_call','type':'function','function':{'name':'submit_expert_result','arguments':json.dumps({'asset_id':'SIM_CHILLER_01','summary':'Corrected structured result; no device effects or recovery claims.'})}}]}
        return msg,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}


def test_invalid_json_gets_feedback_then_corrected_result_without_tools_or_effects(runtime):
    r=runtime;p=Responses(r,False);r.providers['workorder']=p
    result=r.expert('workorder','Read/propose only; no execution.')
    assert p.calls==2 and result['summary'].startswith('Corrected')
    rows=list(map(json.loads,r.trace_path.read_text().splitlines()))
    rejects=[x for x in rows if x['kind']=='tool_rejected']
    assert len(rejects)==1 and rejects[0]['result']['error_kind']=='JSONDecodeError'
    assert not any(x['kind']=='tool_request' for x in rows)
    assert r.state()['expert_results']['workorder']['summary']==result['summary']
    assert not r.state()['operations'] and not r.sim.read('SIM_CHILLER_01')['industrial_operations']


def test_same_malformed_call_stops_after_second_attempt_within_existing_bounds(runtime):
    r=runtime;p=Responses(r,True);r.providers['workorder']=p
    with pytest.raises(NoProgress):r.expert('workorder','Read/propose only; no execution.')
    assert p.calls==2
    assert not r.state()['operations'] and not r.sim.read('SIM_CHILLER_01')['industrial_operations']
