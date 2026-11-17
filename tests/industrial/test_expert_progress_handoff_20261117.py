import json
from pathlib import Path
import pytest
from industrial_agent.efficiency import LoopGuard,NoProgress
from industrial_agent.runtime import Runtime
from industrial_agent.state.protocol import record_evidence
from industrial_agent.expert_context import restore_messages
from tests.industrial.test_continuation import new_env
from tests.industrial.test_expert_context import FakeRag,tool_reply

ROOT=Path(__file__).resolve().parents[2]
PROFILE=ROOT/'configs/industrial/normal_no_progress7_handoff_candidate_20261117.yaml'

def runtime(monkeypatch,backend,combined=True,cls=Runtime):
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(PROFILE if combined else ROOT/'configs/industrial/normal_no_progress7_candidate_20261117.yaml'))
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'read only','permissions':[]});s.close();sim.close()
    rt=cls(env.run_id,providers={r:backend for r in ['coordinator','monitoring','knowledge','workorder']},rag=FakeRag())
    return rt

def test_original_delivery_changes_progress_once_not_on_repeat_or_order(monkeypatch):
    class Never:
        backend='scripted';model='SCRIPTED_TEST_ONLY'
        def chat(self,*a,**kw):raise AssertionError('no generation in guard test')
    rt=runtime(monkeypatch,Never())
    try:
        a=record_evidence(rt.store,'task','search_fault_docs','manual_a','v1',{'original_text':'A'})
        b=record_evidence(rt.store,'task','search_fault_docs','manual_b','v1',{'original_text':'B'})
        state=rt.state();device=rt.sim.public_state(state['asset_id'])
        identity=lambda e:(e['id'],e['content_hash'],e['source_version'])
        for _ in range(7):rt.efficiency.before_model('expert:knowledge',state,device,limit=7,source_delivery=[])
        with pytest.raises(NoProgress):rt.efficiency.before_model('expert:knowledge',state,device,limit=7,source_delivery=[])
        for i in range(7):LoopGuard(rt.store).before_model('expert:knowledge',state,device,limit=7,source_delivery=[identity(a)])
        with pytest.raises(NoProgress):LoopGuard(rt.store).before_model('expert:knowledge',state,device,limit=7,source_delivery=[identity(a),identity(a)])
        first=rt.efficiency.before_model('expert:knowledge',state,device,limit=7,source_delivery=[identity(a),identity(b)])
        second=rt.efficiency.before_model('expert:knowledge',state,device,limit=7,source_delivery=[identity(b),identity(a)])
        assert first==second
        with pytest.raises(ValueError):rt.efficiency.before_model('expert:knowledge',state,device,limit=7,source_delivery=[(a['id'],'wrong','v1')])
        with pytest.raises(ValueError):rt.efficiency.before_model('coordinator',state,device,limit=7,source_delivery=[])
    finally:rt.close()

@pytest.mark.parametrize('combined',[True,False])
def test_real_expert_exhaustion_returns_unaccepted_status_only_when_enabled(monkeypatch,combined):
    class Never:
        backend='scripted';model='SCRIPTED_TEST_ONLY'
        def chat(self,*a,**kw):raise AssertionError('exhaustion must not call model')
    rt=runtime(monkeypatch,Never(),combined)
    try:
        device=rt.sim.public_state('SIM_CHILLER_01');options={'source_delivery':[]} if combined else {}
        for _ in range(7):rt.efficiency.before_model('expert:monitoring',rt.state(),device,limit=7,**options)
        coordinator_key=rt.efficiency.before_model('coordinator',rt.state(),device,limit=7)
        if not combined:
            with pytest.raises(NoProgress):rt.expert('monitoring','Read facts only.')
        else:
            status=rt.expert('monitoring','Read facts only.')
            assert status['status']=='expert_no_progress' and status['expert_result_accepted'] is False
            assert rt.state()['lifecycle']=='RUNNING' and rt.state()['expert_results']=={}
            assert rt.public_state()['context_supplement']==status
            # Recording the return itself must not manufacture real progress
            # or clear the coordinator's persisted repetition count.
            assert rt.efficiency.before_model('coordinator',rt.state(),device,limit=7)==coordinator_key
            for _ in range(5):rt.efficiency.before_model('coordinator',rt.state(),device,limit=7)
            with pytest.raises(NoProgress):rt.efficiency.before_model('coordinator',rt.state(),device,limit=7)
            assert rt.state()['operations']=={} and rt.state()['budget']['api_calls']==0
            assert any((rt.env.root/'expert_contexts').glob('*.json'))
    finally:rt.close()

def test_actual_manual_read_is_delivered_then_final_submission_still_validated(monkeypatch):
    class Backend:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=16384;calls=0
        def chat(self,messages,**options):
            self.calls+=1
            decoded=restore_messages(messages)
            if self.calls==1:reply=tool_reply('search_fault_docs',{'query':'applicable source'},'search')
            elif self.calls==2:
                found=json.loads(decoded[-1]['content']);self.eid=found['evidence'][0]['evidence_id']
                reply=tool_reply('read_evidence',{'evidence_id':self.eid},'read')
            else:reply=tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01','summary':'Actual original read','evidence_ids':[self.eid]},'done')
            return reply,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    backend=Backend();rt=runtime(monkeypatch,backend);observed=[];original=rt.efficiency.before_model
    def record(*a,**kw):observed.append(kw.get('source_delivery'));return original(*a,**kw)
    rt.efficiency.before_model=record
    try:
        result=rt.expert('knowledge','Read actual source and report.')
        assert result['evidence_ids']==[backend.eid] and backend.calls==3
        assert observed[0]==[] and observed[1]==[] and observed[2][0][0]==backend.eid
        assert rt.state()['budget']['api_calls']==0
    finally:rt.close()

def test_repeated_invalid_evidence_is_not_softened_by_handoff_policy(monkeypatch):
    class Invalid:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=16384;calls=0
        def chat(self,*args,**options):
            self.calls+=1
            return tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01','summary':'Bad citation','evidence_ids':['fabricated']},'invalid'),{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    backend=Invalid();rt=runtime(monkeypatch,backend)
    try:
        with pytest.raises(NoProgress):rt.expert('monitoring','Report actual evidence only.')
        assert backend.calls==2 and rt.state()['expert_results']=={}
        assert not rt.state().get('context_supplement')
    finally:rt.close()


def test_combined_profile_preserves_all_other_budgets_and_guards():
    import copy,yaml
    original=yaml.safe_load((ROOT/'configs/industrial/normal_expert_cap16384_max_input128000_candidate_20261117.yaml').read_text())
    combined=yaml.safe_load(PROFILE.read_text());g=combined['generation']
    assert g.pop('expert_source_progress_policy')=='versioned_original_delivery_v1'
    assert g.pop('expert_no_progress_policy')=='return_to_coordinator_v1'
    assert g['max_no_progress_visits']==7
    g['max_no_progress_visits']=3
    assert combined==original


def test_real_coordinator_observes_return_and_itself_chooses_other_route(monkeypatch):
    from industrial_agent.normal_prompt_20261117 import NormalRuntime
    class Forbidden:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=16384
        def chat(self,*args,**kw):raise AssertionError('exhausted knowledge expert must not generate')
    rt=runtime(monkeypatch,Forbidden(),cls=NormalRuntime);rt.prompt_variant='chinese'
    class Coordinator:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=4096;calls=0
        def chat(self,messages,**kw):
            self.calls+=1
            if kw.get('max_tokens')==384:
                return {'role':'assistant','content':'本任务仅限仿真；已取得实际观测，只读查询完成，未维修设备。'},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
            view=json.loads(restore_messages(messages)[1]['content'])['current_state']
            action={'task_id':view['task_id'],'state_version':view['state_version']}
            if self.calls==1:action.update(action='delegate_knowledge',instruction='Read actual applicable knowledge.')
            elif self.calls==2:
                assert view['context_supplement']['expert_result_accepted'] is False
                assert view['context_supplement']['status']=='expert_no_progress'
                action.update(action='delegate_monitoring',instruction='Read current real state only.')
            else:action.update(action='finish',lifecycle='COMPLETED',instruction='Answer the read-only query from actual observation.')
            return {'role':'assistant','content':json.dumps(action)},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    class Monitor:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=16384;calls=0
        def chat(self,*args,**kw):
            self.calls+=1
            response=(tool_reply('sim_read_state',{},'state') if self.calls==1 else tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01','summary':'Actual query observation','evidence_ids':[]},'done'))
            return response,{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    coordinator=Coordinator();rt.providers['coordinator']=coordinator;rt.providers['monitoring']=Monitor()
    try:
        device=rt.sim.public_state('SIM_CHILLER_01')
        for _ in range(7):rt.efficiency.before_model('expert:knowledge',rt.state(),device,limit=7,source_delivery=[])
        result=rt.run()
        assert result['lifecycle']=='COMPLETED' and coordinator.calls==4
        assert result['budget']['coordinator_steps']==3  # plus one ordinary local summary
        assert 'knowledge' not in result['expert_results'] and result['operations']=={}
        assert result['budget']['api_calls']==0
    finally:rt.close()
