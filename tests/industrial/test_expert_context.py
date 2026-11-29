import copy
import hashlib
import json

import pytest

from industrial_agent.expert_context import (intern_messages,restore_messages,semantic_messages,
    retrieval_navigation,expert_view,require_reviewed_sources,REF,POOL,OBJECT,JSON_VALUE,TEXT_VALUE)
from industrial_agent.state.store import Conflict,digest
from industrial_agent.state.protocol import record_evidence,user_message
from industrial_agent.runtime import Runtime
from tests.industrial.test_continuation import new_env


def source(text=None,version='v1'):
    text=text or 'Pump #1 / CondPump2Fault / Cnd != cnd / 19200 kBs; conditional original. '*80
    return {'id':'manual_fragment','section':'6.1.5','pdf_page':45,'title':'Official condition',
            'source_id':'manual_v1','source_url':'https://example.invalid/manual',
            'source_sha256':'a'*64,'original_text':text,'tables':[{'rows':[['Pump #1','Cnd'],['19200 kBs','cnd']]}],
            'content_hash':hashlib.sha256(text.encode()).hexdigest(),'applicability':{'controller':version},
            'summary_zh':'目录导航，不是原文核验。'}


def evidence(chunk=None):
    chunk=chunk or source()
    return {'id':'e_actual','asset_id':'SIM_CHILLER_01','source_tool':'search_fault_docs',
            'source_id':chunk['id'],'source_version':chunk['content_hash'],'content_hash':digest(chunk),
            'observed_at':'t1','retrieved_at':'t2','quality':'valid','unit':None,
            'applicability':chunk['applicability'],'content':chunk}


def test_codec_roundtrip_preserves_every_json_value_and_native_tool_link():
    long=source()['original_text']
    value={'permissions':['sim_stop'],'approval':{'hash':'exact','revoked':False},
           'receipt':{'operation_id':'op1','execution_status':'unknown','after_version':None},
           'original_text':long,'table':[long,long]}
    messages=[{'role':'system','content':'rules'}, {'role':'user','content':json.dumps(value)},
              {'role':'assistant','content':None,'reasoning_content':'keep exact reasoning',
               'tool_calls':[{'id':'actual_call','type':'function','function':{'name':'read_evidence','arguments':'{"evidence_id":"e_actual"}'}}]},
              {'role':'tool','tool_call_id':'actual_call','content':json.dumps(value)},
              {'role':'user','content':'non-JSON correction text'}]
    original=copy.deepcopy(messages);wire,stats=intern_messages(messages)
    assert stats['codec_applied'] and stats['after_bytes']<stats['before_bytes']*.6
    assert semantic_messages(restore_messages(wire))==semantic_messages(original)
    assistant=next(m for m in wire if m['role']=='assistant')
    assert assistant==original[2]
    assert messages==original and next(m for m in wire if m['role']=='tool')['tool_call_id']=='actual_call'


def test_reserved_source_keys_are_escaped_not_executed_as_pool_references():
    malicious={REF:'not-a-real-ref',OBJECT:['literal object'],JSON_VALUE:'literal json',TEXT_VALUE:'literal text',POOL:'literal pool',
               'source':source()['original_text']}
    messages=[{'role':'user','content':json.dumps(malicious)},{'role':'tool','tool_call_id':'x','content':json.dumps(malicious)}]
    wire,stats=intern_messages(messages)
    assert stats['codec_applied']
    assert semantic_messages(restore_messages(wire))==semantic_messages(messages)


def test_small_context_falls_back_without_encoding_overhead():
    messages=[{'role':'system','content':'rules'},{'role':'user','content':'{"goal":"read"}'}]
    wire,stats=intern_messages(messages)
    assert wire==messages and not stats['codec_applied'] and stats['before_bytes']==stats['after_bytes']


def test_codec_rejects_corrupted_dictionary_before_any_remote_use():
    value={'text':source()['original_text']}
    messages=[{'role':'system','content':'rules'},{'role':'user','content':json.dumps([value,value])}]
    wire,stats=intern_messages(messages);assert stats['codec_applied']
    i=next(i for i,m in enumerate(wire) if m['role']=='user' and POOL in json.loads(m['content']))
    payload=json.loads(wire[i]['content']);key=next(iter(payload[POOL]));payload[POOL][key]='corrupted'
    wire[i]['content']=json.dumps(payload)
    with pytest.raises(ValueError,match='integrity'):restore_messages(wire)


def test_role_navigation_keeps_safety_state_and_complete_original_available():
    e=evidence();state={'goal':'maintain','goal_version':2,'permissions':['sim_stop'],'state_version':40,
        'approval':{'proposal_hash':'approved','revoked':False},'proposal':{'payload':{'action':'sim_stop'}},
        'operation_details':[{'execution_status':'unknown','operation_id':'op'}],
        'environment_feedback':{'observations':[{'timestamp':1,'flow':20}]},
        'evidence':{e['id']:e},'plan_nodes':[{'goal_version':2,'business_versions':{'device':'rev4'}}]}
    original=copy.deepcopy(state)
    for role in ('monitoring','knowledge','workorder','single'):
        projected=expert_view(state,role)
        for key in set(state)-{'evidence'}:assert projected[key]==state[key]
        assert projected['evidence'][e['id']]['content']['full_content_tool']['expected_content_hash']==e['content_hash']
        assert 'original_text' not in projected['evidence'][e['id']]['content']
    assert state==original
    result={'status':'FOUND','evidence':[{**e['content'],'evidence_id':e['id']}]}
    nav=retrieval_navigation(result,state['evidence'])
    assert 'original_text' not in nav['evidence'][0] and result['evidence'][0]['original_text']==e['content']['original_text']
    assert nav['evidence'][0]['full_content_tool']['expected_source_version']==e['source_version']


def test_citation_requires_current_full_source_read_not_only_navigation():
    e=evidence();result={'evidence_ids':[e['id']],'hypotheses':[]}
    with pytest.raises(ValueError,match='original source not read'):require_reviewed_sources(result,{e['id']:e},set())
    require_reviewed_sources(result,{e['id']:e},{(e['id'],e['content_hash'],e['source_version'])})
    changed={**e,'content_hash':'b'*64}
    with pytest.raises(ValueError):require_reviewed_sources(result,{e['id']:changed},{(e['id'],e['content_hash'],e['source_version'])})
    # A candidate list can be left in state without falsely citing unread documents.
    require_reviewed_sources({'evidence_ids':[],'hypotheses':[]},{e['id']:e},set())


def test_retrieval_cannot_mark_stale_or_changed_full_original_as_current():
    e=evidence();chunk={**e['content'],'evidence_id':e['id']}
    chunk['tables']=[{'silently_changed':'value'}]
    with pytest.raises(ValueError,match='changed before context'):
        retrieval_navigation({'evidence':[chunk]},{e['id']:e},inline_limit_bytes=4096)


class FakeRag:
    def __init__(self):self.chunk=source()
    def search(self,*args,**kwargs):return {'status':'FOUND','evidence':[copy.deepcopy(self.chunk)],'missing_conditions':[],'answer_status':'NOT_VERIFIED'}


def runtime_with(model):
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'read source','permissions':[]});s.close();sim.close()
    return Runtime(env.run_id,providers={k:model for k in ('coordinator','monitoring','knowledge','workorder')},rag=FakeRag())


def tool_reply(name,arguments,call_id):
    return {'role':'assistant','content':None,'tool_calls':[{'id':call_id,'type':'function','function':{'name':name,'arguments':json.dumps(arguments)}}]}


def test_live_expert_navigation_full_read_then_typed_submission_without_paid_calls():
    class Model:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,messages,**options):
            self.calls+=1
            view=restore_messages(messages)
            if self.calls==1:return tool_reply('search_fault_docs',{'query':'condenser manual'},'search'),{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
            last=json.loads(view[-1]['content'])
            if self.calls==2:
                nav=last['evidence'][0];self.eid=nav['evidence_id']
                assert 'original_text' not in nav
                args={k:v for k,v in nav['full_content_tool'].items() if k!='name'}
                return tool_reply('read_evidence',args,'read'),{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
            assert last['content']['original_text']==source()['original_text']
            result={'asset_id':'SIM_CHILLER_01','summary':'原文已读取，内容仅限仿真候选依据。','evidence_ids':[self.eid]}
            return tool_reply('submit_expert_result',result,'submit'),{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    model=Model();r=runtime_with(model)
    # This test exercises explicit navigation/read, independent of the active
    # profile's inline threshold. Inline-original delivery has separate tests.
    r.meter.config['generation']['retrieval_inline_max_bytes']=0
    try:
        result=r.expert('knowledge','Read the needed original and cite it.')
        assert result['evidence_ids']==[model.eid] and model.calls==3
        assert r.state()['budget']['api_calls']==0
        history=next((r.env.root/'expert_contexts').glob('*.json'));saved=json.loads(history.read_text())
        assert len(saved['reviewed_sources'])==1
        raw=[json.loads(m['content']) for m in saved['raw_messages'] if m['role']=='tool']
        assert raw[0]['evidence'][0]['original_text']==source()['original_text']
        assert r.state()['evidence'][model.eid]['content']['tables']==source()['tables']
    finally:r.close()


def test_read_evidence_rejects_wrong_advertised_version():
    class Model:backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048
    r=runtime_with(Model())
    try:
        result=r.execute_tool('knowledge','search_fault_docs',{'query':'manual'})
        eid=result['evidence'][0]['evidence_id']
        with pytest.raises(Conflict):r.execute_tool('knowledge','read_evidence',{'evidence_id':eid,'expected_content_hash':'x'*64})
        assert r.execute_tool('knowledge','read_evidence',{'evidence_id':eid})['content']['original_text']==source()['original_text']
    finally:r.close()


def test_small_retrieval_inlines_complete_source_and_needs_no_extra_read_turn():
    class Model:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,messages,**options):
            self.calls+=1
            if self.calls==1:
                return tool_reply('search_fault_docs',{'query':'manual'},'search'),{}
            last=json.loads(restore_messages(messages)[-1]['content'])
            assert last['originals_inlined'] is True
            assert last['evidence'][0]['original_text']=='Exact small original: Pump #1 / Cnd != cnd.'
            return tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01',
                'summary':'Complete small source delivered.',
                'evidence_ids':[last['evidence'][0]['evidence_id']]},'submit'),{}
    model=Model();r=runtime_with(model)
    r.rag.chunk=source('Exact small original: Pump #1 / Cnd != cnd.')
    try:
        assert r.expert('knowledge','Read and cite')['evidence_ids']
        assert model.calls==2 and r.state()['budget']['api_calls']==0
    finally:r.close()


def test_original_read_cannot_be_cited_in_same_parallel_tool_batch_before_delivery():
    class Model:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,messages,**options):
            self.calls+=1
            if self.calls==1:return tool_reply('search_fault_docs',{'query':'manual'},'search'),{}
            last=json.loads(restore_messages(messages)[-1]['content'])
            if self.calls==2:
                self.eid=last['evidence'][0]['evidence_id']
                reply=tool_reply('read_evidence',{'evidence_id':self.eid},'read')
                reply['tool_calls']+=tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01',
                    'summary':'Premature citation','evidence_ids':[self.eid]},'premature')['tool_calls']
                return reply,{}
            assert last['execution_not_confirmed'] is True
            return tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01',
                'summary':'Now delivered','evidence_ids':[self.eid]},'valid'),{}
    model=Model();r=runtime_with(model)
    try:
        assert r.expert('knowledge','Read and cite')['summary']=='Now delivered'
        assert model.calls==3
    finally:r.close()


def test_codec_keeps_different_source_versions_and_later_system_messages():
    first=source();second=source(version='v2');second['original_text']+=' New revision.'
    messages=[{'role':'system','content':'first rules'},
              {'role':'user','content':json.dumps([first,first,second,second])},
              {'role':'system','content':'later rules','name':'literal_metadata'}]
    wire,stats=intern_messages(messages)
    assert stats['codec_applied']
    restored=restore_messages(wire)
    assert semantic_messages(restored)==semantic_messages(messages)
    assert restored[-1]==messages[-1]


def test_cancellation_during_generation_rejects_plain_final_result():
    class Model:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048
        def chat(self,*a,**k):
            user_message(r.store,'task','cancel',cancel=True)
            return {'role':'assistant','content':json.dumps({'asset_id':'SIM_CHILLER_01',
                'summary':'Late result','evidence_ids':[]})},{}
    r=runtime_with(Model())
    try:
        result=r.expert('knowledge','Read sources')
        assert result['expert_result_accepted'] is False
        assert r.state()['lifecycle']=='CANCELLED' and not r.state()['expert_results']
    finally:r.close()


def test_cancellation_during_first_tool_prevents_rest_of_tool_batch_and_generation():
    class Model:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,*a,**k):
            self.calls+=1
            message=tool_reply('search_fault_docs',{'query':'manual'},'one')
            message['tool_calls']+=tool_reply('sim_read_state',{},'two')['tool_calls']
            return message,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    model=Model();r=runtime_with(model);execute=r.execute_tool;executed=[]
    def cancel(role,name,args,**kwargs):
        executed.append(name);result=execute(role,name,args,**kwargs)
        user_message(r.store,'task','cancel',cancel=True)
        return result
    r.execute_tool=cancel
    try:
        result=r.expert('knowledge','Read sources')
        assert model.calls==1 and executed==['search_fault_docs']
        assert result['expert_result_accepted'] is False and r.state()['lifecycle']=='CANCELLED'
    finally:r.close()
