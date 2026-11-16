"""Synthetic and local guard regressions. No paid endpoint is contacted."""
import json
import sqlite3
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from industrial_agent import provider, spending
from industrial_agent.api_config import MODELS, PROFILE_SHA256
from industrial_agent.api_sizing import input_bytes, consistent_usage
from industrial_agent.budget import Meter, BudgetExhausted
from industrial_agent.efficiency import LoopGuard, NoProgress
from industrial_agent.state.store import Store
from tests.industrial.test_spending import setup


def valid_usage(total=20):
    return {'prompt_tokens':total-5,'completion_tokens':5,'total_tokens':total}


def test_all_serialized_options_are_reserved_and_oversize_schema_is_rejected(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    with pytest.raises(spending.SpendingBlocked,match='input'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512,'response_format':{'schema':'x'*65000}})
    assert not (tmp_path/'ledger.sqlite').exists()


def test_shared_serial_slot_prevents_parallel_spend_and_releases_after_receipt(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,max_calls=10,max_inflight=1)
    def attempt(_):
        try:return spending.reserve(MODELS['judge'],[],{'max_tokens':512})
        except spending.SpendingBlocked:return None
    with ThreadPoolExecutor(max_workers=6) as pool:rows=list(pool.map(attempt,range(6)))
    active=[r for r in rows if r]
    assert len(active)==1
    spending.settle(active[0],valid_usage(),200)
    assert attempt(0) is not None


def test_duplicate_judge_request_cannot_be_repaid_from_new_trace_or_larger_output(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,max_inflight=1)
    kwargs={'purpose':'judge','request_scope':'offline_judge'}
    r=spending.reserve(MODELS['judge'],[],{'max_tokens':512},**kwargs)
    spending.settle(r,valid_usage(),200)
    with pytest.raises(spending.SpendingBlocked,match='duplicate'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':1024},**kwargs)
    # Independent episode scopes remain available for genuine on-policy groups.
    assert spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='expert',request_scope='independent_episode')


def test_unknown_usage_cannot_be_bypassed_by_new_batch_id(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,max_inflight=3)
    r=spending.reserve(MODELS['judge'],[],{'max_tokens':512})
    spending.settle(r,None,200)
    cfg['batch_id']='new_batch'
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(spending.SpendingBlocked,match='unreconciled'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512})


def test_settlement_receipt_failure_retains_slot_and_prevents_double_settlement(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,max_inflight=1)
    r=spending.reserve(MODELS['judge'],[],{'max_tokens':512})
    def fail(*a,**k):raise OSError('synthetic receipt failure')
    monkeypatch.setattr(spending,'persist',fail)
    with pytest.raises(OSError):spending.settle(r,valid_usage(),200)
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT status,actual FROM reservations').fetchone()==('settling',20)
    with pytest.raises(spending.SpendingBlocked,match='inflight'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512})
    with pytest.raises(spending.SpendingBlocked,match='already settled'):
        spending.settle(r,valid_usage(21),200)


@pytest.mark.parametrize('failure',['length','missing_usage','bad_usage','wrong_model'])
def test_failed_paid_response_halts_other_jobs_after_one_request(tmp_path,monkeypatch,failure):
    cfg=setup(tmp_path,monkeypatch,max_calls=10)
    calls=[]
    def handle(request):
        calls.append(request)
        data={'model':MODELS['judge'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'{}'}}],'usage':valid_usage()}
        if failure=='length':data['choices'][0]['finish_reason']='length'
        if failure=='missing_usage':del data['usage']
        if failure=='bad_usage':data['usage']['total_tokens']=1
        if failure=='wrong_model':data['model']='unexpected'
        return httpx.Response(200,json=data,request=request)
    real=httpx.Client
    monkeypatch.setattr(provider,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(provider,'credential',lambda *args:'mock-never-logged')
    first=provider.Provider(MODELS['judge'],tmp_path/'first.jsonl',max_tokens=512)
    with pytest.raises(Exception):first.chat([{'role':'user','content':'public'}])
    second=provider.Provider(MODELS['judge'],tmp_path/'other.jsonl',max_tokens=512)
    with pytest.raises(spending.SpendingBlocked):second.chat([{'role':'user','content':'different job'}])
    assert len(calls)==1
    with sqlite3.connect(cfg['ledger_path']) as db:
        reserved,actual=db.execute('SELECT reserved,actual FROM reservations').fetchone()
    assert reserved>512 and actual==(None if failure in {'missing_usage','bad_usage'} else 20)


def test_per_purpose_calibration_requires_exact_hashed_evidence(tmp_path,monkeypatch):
    from industrial_agent import judge_stages
    monkeypatch.setattr(judge_stages,'stage_proof',lambda *args: {'synthetic_stage_only':True})
    from industrial_agent.config import load_budget
    from industrial_agent.api_calibration import prompt_contract_sha256
    cfg=setup(tmp_path,monkeypatch,generation_calibration_required=True,generation_calibrations={})
    with pytest.raises(spending.SpendingBlocked,match='not calibrated'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='judge')
    assert not Path(cfg['ledger_path']).exists()
    # Synthetic evidence in tmp only; no real acceptance is created.
    proof=tmp_path/'synthetic_proof.json'
    proof.write_text(json.dumps({'status':'accepted','purpose':'judge','model':MODELS['judge'],'api_profile_sha256':PROFILE_SHA256,
                               'budget_sha256':load_budget()[1]['sha256'],'prompt_contract_sha256':prompt_contract_sha256(),
                               'max_tokens':512,'max_input_bytes':64000,'samples':3,'complete_valid_visible_outputs':3,
                               'truncated_outputs':0,'max_observed_completion_tokens':100}))
    cfg['generation_calibrations']={'judge':{'path':str(proof),'sha256':hashlib.sha256(proof.read_bytes()).hexdigest()}}
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(spending.SpendingBlocked,match='exact purpose'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':1024},purpose='judge')
    r=spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='judge')
    spending.settle(r,valid_usage(),200)
    proof.write_text('{}')
    with pytest.raises(spending.SpendingBlocked,match='hash mismatch'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='judge')


def test_small_batch_cannot_pay_for_half_of_a_task(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,max_calls=20,batch_token_limit=500000,complete_task_envelope_required=True)
    with pytest.raises(spending.SpendingBlocked,match='complete planned task'):
        spending.require_task_envelope({'limits':{'api_calls':40,'input_plus_output_tokens':120000}},task_scope='task_a')
    assert not (tmp_path/'ledger.sqlite').exists()


def store_and_meter(tmp_path):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    return s,Meter(s,'task')


def test_meter_reserves_effective_override_and_keeps_incurred_overrun(tmp_path):
    s,m=store_and_meter(tmp_path)
    class Fake:
        backend='scripted';max_tokens=2048;last_usage=None
        def chat(self,*a,**kw):return {},valid_usage()
    m.config['limits']['input_plus_output_tokens']=1400
    assert input_bytes([],{'max_tokens':128})+128<1400
    m.chat(Fake(),[],max_tokens=128)
    assert s.load_task('task')['budget']['tokens']==20
    f=Fake();f.chat=lambda *a,**kw:({},valid_usage(5000))
    with pytest.raises(BudgetExhausted,match='incurred'):
        m.chat(f,[],max_tokens=128)
    assert s.load_task('task')['budget']['tokens']==5020
    s.close()


def test_local_preflight_rejection_does_not_fabricate_api_charge(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    s,m=store_and_meter(tmp_path)
    class Fake:
        backend='api';model=MODELS['judge'];max_tokens=512;last_usage=None;last_request_sent=False
        def chat(self,*a,**kw):raise spending.SpendingBlocked('synthetic preflight')
    with pytest.raises(spending.SpendingBlocked):m.chat(Fake(),[])
    b=s.load_task('task')['budget']
    assert b['api_calls']==b['tokens']==b['unknown_usage_calls']==0
    s.close()


def test_loop_guard_ignores_accounting_survives_restart_and_allows_new_feedback(tmp_path):
    s,m=store_and_meter(tmp_path);g=LoopGuard(s)
    for i in range(3):
        m.add(coordinator_steps=1)
        g.before_model('coordinator',s.load_task('task'),{'simulation_time':0})
    s.close();s=Store(tmp_path/'state.sqlite',ephemeral=True);g=LoopGuard(s)
    with pytest.raises(NoProgress):g.before_model('coordinator',s.load_task('task'),{'simulation_time':0})
    g.before_model('coordinator',s.load_task('task'),{'simulation_time':1})
    g.observe('knowledge','read_evidence',{'content':'new complete source','retrieved_at':'t1'})
    g.before_model('coordinator',s.load_task('task'),{'simulation_time':0})
    g.observe('knowledge','read_evidence',{'content':'new complete source','retrieved_at':'t2'})
    assert s.connection.execute('SELECT COUNT(*) FROM efficiency_observations').fetchone()[0]==1
    s.close()


def test_loop_guard_catches_oscillation_without_treating_each_version_as_progress(tmp_path):
    s,m=store_and_meter(tmp_path);g=LoopGuard(s)
    for _ in range(3):
        for time in (0,1):g.before_model('coordinator',s.load_task('task'),{'simulation_time':time})
    with pytest.raises(NoProgress):g.before_model('coordinator',s.load_task('task'),{'simulation_time':0})
    s.close()


@pytest.mark.parametrize('usage',[{'prompt_tokens':10,'completion_tokens':5,'total_tokens':1},
    {'prompt_tokens':10,'completion_tokens':5,'total_tokens':15,'completion_tokens_details':{'reasoning_tokens':6}},
    {'prompt_tokens':10,'completion_tokens':5,'total_tokens':15,'completion_tokens_details':[]}])
def test_usage_arithmetic_and_reasoning_are_checked(usage):
    if usage.get('completion_tokens_details')==[]:
        usage['completion_tokens_details']=['invalid']
    assert not consistent_usage(usage)


def test_task_envelope_ownership_survives_restart_and_excludes_other_jobs(tmp_path,monkeypatch):
    cfg=setup(tmp_path,monkeypatch,max_calls=10,batch_token_limit=100000,max_inflight=1,complete_task_envelope_required=True)
    budget={'limits':{'api_calls':3,'input_plus_output_tokens':20000}}
    spending.require_task_envelope(budget,task_scope='task_a')
    spending.require_task_envelope(budget,task_scope='task_a')  # Same task resumes without clearing usage.
    with pytest.raises(spending.SpendingBlocked,match='owns this batch'):
        spending.require_task_envelope(budget,task_scope='task_b')
    with pytest.raises(spending.SpendingBlocked,match='another task envelope'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='judge')
    r=spending.reserve(MODELS['judge'],[],{'max_tokens':512},purpose='expert_monitoring',task_scope='task_a')
    spending.settle(r,valid_usage(),200)
    spending.release_task_envelope(cfg,'task_a')
    spending.require_task_envelope(budget,task_scope='task_b')
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT COUNT(*),SUM(actual) FROM reservations').fetchone()==(1,20)


def test_incomplete_response_never_causes_expert_regeneration(tmp_path,monkeypatch):
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'read only','permissions':[]})
    s.close();sim.close()
    class Truncated:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,*a,**k):
            self.calls+=1
            raise provider.IncompleteResponseError('length')
    p=Truncated();r=Runtime(env.run_id,providers={k:p for k in ('coordinator','monitoring','knowledge','workorder')})
    try:
        with pytest.raises(provider.IncompleteResponseError):r.expert('monitoring','read')
        assert p.calls==1
    finally:r.close()


def test_expert_invalid_results_stop_at_three_and_prompt_matches_actual_steps():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'read only','permissions':[]})
    s.close();sim.close()
    class Invalid:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=2048;calls=0
        def chat(self,messages,**kw):
            self.calls+=1
            assert 'budget is 8 model turns' in messages[0]['content']
            assert 'budget is 64 steps' not in messages[0]['content']
            return {'role':'assistant','content':json.dumps({'invalid_nonce':self.calls})},valid_usage()
    p=Invalid();r=Runtime(env.run_id,providers={k:p for k in ('coordinator','monitoring','knowledge','workorder')})
    try:
        with pytest.raises(NoProgress,match='invalid structured'):r.expert('monitoring','read')
        assert p.calls==3
    finally:r.close()


def test_single_agent_spending_block_stops_in_one_attempt_and_skips_summary():
    from tests.industrial.test_continuation import new_env
    from scripts.industrial.single_agent_baseline import SingleAgentRuntime
    env,s,sim=new_env();s.close();sim.close()
    class Blocked:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=512;calls=0
        def chat(self,*a,**kw):
            self.calls+=1
            raise spending.SpendingBlocked('synthetic batch halt')
    p=Blocked();r=SingleAgentRuntime(env.run_id,providers={k:p for k in ('coordinator','monitoring','knowledge','workorder')})
    try:
        r.bootstrap_task('read','query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':'read','kind':'query'})
        result=r.run()
        assert result['lifecycle']=='FAILED_BLOCKED' and p.calls==1
    finally:r.close()


def test_identical_invalid_response_is_not_paid_a_third_time():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    env,s,sim=new_env();s.close();sim.close()
    class Invalid:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=512;calls=0
        def chat(self,*a,**kw):
            self.calls+=1
            return {'role':'assistant','content':'{}'},valid_usage()
    p=Invalid();r=Runtime(env.run_id,providers={k:p for k in ('coordinator','monitoring','knowledge','workorder')})
    try:
        r.bootstrap_task('read','query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':'read','kind':'query'})
        result=r.run()
        assert result['lifecycle']=='FAILED_BLOCKED'
        assert result['outcome']['reason']=='identical invalid coordinator output repeated'
        assert p.calls==2
    finally:r.close()


def test_empty_output_still_halts_without_regeneration(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,output_utilization_warning_ratio=0.9)
    calls=[]
    def handle(request):
        calls.append(request)
        usage=valid_usage()
        return httpx.Response(200,json={'model':MODELS['judge'],'usage':usage,
            'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'','reasoning_content':'synthetic'}}]},request=request)
    real=httpx.Client
    monkeypatch.setattr(provider,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(provider,'credential',lambda *args:'synthetic')
    p=provider.Provider(MODELS['judge'],tmp_path/'trace.jsonl',max_tokens=512)
    with pytest.raises(provider.IncompleteResponseError):
        p.chat([{'role':'user','content':'public'}])
    with pytest.raises(spending.SpendingBlocked):p.chat([{'role':'user','content':'different'}])
    assert len(calls)==1


@pytest.mark.parametrize('completion_tokens,native',[(500,False),(512,False),(512,True)])
def test_complete_near_cap_response_is_retained_warned_and_settled_without_retry(tmp_path,monkeypatch,completion_tokens,native):
    cfg=setup(tmp_path,monkeypatch,output_utilization_warning_ratio=0.9)
    calls=[]
    message={'role':'assistant','content':'{}','reasoning_content':'preserve reasoning'}
    if native:
        message['content']=None
        message['tool_calls']=[{'id':'exact_id','type':'function','function':{'name':'read_evidence','arguments':'{"evidence_id":"exact_evidence"}'}}]
    def handle(request):
        calls.append(request)
        return httpx.Response(200,json={'model':MODELS['judge'],
            'usage':{'prompt_tokens':10,'completion_tokens':completion_tokens,'total_tokens':completion_tokens+10},
            'choices':[{'finish_reason':'tool_calls' if native else 'stop','message':message}]},request=request)
    real=httpx.Client
    monkeypatch.setattr(provider,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(provider,'credential',lambda *args:'synthetic')
    p=provider.Provider(MODELS['judge'],tmp_path/'trace.jsonl',max_tokens=512)
    result,usage=p.chat([{'role':'user','content':'public'}])
    assert result==message and usage['total_tokens']==completion_tokens+10 and len(calls)==1
    events=[json.loads(line) for line in p.trace.read_text().splitlines()]
    warnings=[e for e in events if e['kind']=='output_utilization_warning']
    assert len(warnings)==1 and warnings[0]['response_discarded'] is False
    assert warnings[0]['automatic_retry'] is False and warnings[0]['automatic_budget_increase'] is False
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT actual FROM reservations').fetchone()[0]==completion_tokens+10
        assert db.execute('SELECT COUNT(*) FROM halted_batches').fetchone()[0]==0


@pytest.mark.parametrize('observed',[460,500,512,513,True,0])
def test_calibration_valid_complete_outputs_need_no_arbitrary_ten_percent_margin(tmp_path,monkeypatch,observed):
    from industrial_agent.config import load_budget
    from industrial_agent.api_calibration import prompt_contract_sha256,require_calibration
    proof=tmp_path/'synthetic_only.json'
    proof.write_text(json.dumps({'status':'accepted','purpose':'judge','model':MODELS['judge'],
        'api_profile_sha256':PROFILE_SHA256,'budget_sha256':load_budget()[1]['sha256'],
        'prompt_contract_sha256':prompt_contract_sha256(),'max_tokens':512,'max_input_bytes':64000,
        'samples':3,'complete_valid_visible_outputs':3,'truncated_outputs':0,
        'max_observed_completion_tokens':observed}))
    cfg={'generation_calibration_required':True,'generation_calibrations':{'judge':{
        'path':str(proof),'sha256':hashlib.sha256(proof.read_bytes()).hexdigest()}}}
    if type(observed) is int and 0<observed<=512:
        require_calibration(cfg,'judge',MODELS['judge'],512,2000)
    else:
        with pytest.raises(spending.SpendingBlocked):require_calibration(cfg,'judge',MODELS['judge'],512,2000)


def test_obsolete_pause_threshold_is_rejected_before_any_reservation(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,output_utilization_pause_ratio=0.9)
    with pytest.raises(spending.SpendingBlocked,match='obsolete'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':512})
    assert not (tmp_path/'ledger.sqlite').exists()


def test_local_model_tokens_are_counted_without_fabricating_paid_api_calls(tmp_path):
    s,m=store_and_meter(tmp_path)
    class Local:
        backend='local';max_tokens=512
        def chat(self,*a,**k):return {},valid_usage()
    m.chat(Local(),[])
    b=s.load_task('task')['budget']
    assert b['tokens']==20 and b['api_calls']==b['unknown_usage_calls']==0
    s.close()


def test_reworded_retrieval_without_new_sources_does_not_reset_loop_guard(tmp_path):
    from industrial_agent.state.protocol import record_evidence
    s,m=store_and_meter(tmp_path);g=LoopGuard(s)
    for i in range(3):
        record_evidence(s,'task','search_fault_docs_result','query_'+str(i),'v'+str(i),{'query':'variant_'+str(i),'document_ids':[]})
        g.observe('knowledge','search_fault_docs',{'query':'variant_'+str(i),'retrieval_evidence_id':'new_'+str(i),'evidence':[]})
        g.before_model('expert:knowledge',s.load_task('task'),{})
    with pytest.raises(NoProgress):g.before_model('expert:knowledge',s.load_task('task'),{})
    assert s.connection.execute('SELECT COUNT(*) FROM efficiency_observations').fetchone()[0]==0
    s.close()


def test_distinct_complete_evidence_reads_are_useful_progress(tmp_path):
    s,m=store_and_meter(tmp_path);g=LoopGuard(s)
    for i in range(6):
        g.observe('knowledge','read_evidence',{'content':'source '+str(i),'source_version':'v1'})
        g.before_model('expert:knowledge',s.load_task('task'),{})
    s.close()


def test_orphaned_paid_trace_blocks_runtime_resume_before_new_generation():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    from industrial_agent.backends import ScriptedBackend
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'read','permissions':[]})
    s.close();sim.close()
    class Orphan:
        backend='api';model=MODELS['experts'];max_tokens=512;calls=0
        trace=env.root/'orphan.api.jsonl'
        def chat(self,*a,**k):self.calls+=1;raise AssertionError('must not call after orphaned charge')
    Orphan.trace.write_text(json.dumps({'kind':'request','request':1})+'\n')
    p=Orphan();providers={k:ScriptedBackend([],env.root/(k+'.scripted.jsonl')) for k in ('monitoring','knowledge','workorder')}
    providers['coordinator']=p;r=Runtime(env.run_id,providers=providers)
    try:
        result=r.run()
        assert result['lifecycle']=='FAILED_BLOCKED' and p.calls==0
        assert result['outcome']['reason']=='unreconciled_prior_api_usage'
    finally:r.close()


def _isolated_reservation_worker(_):
    try:
        result=spending.reserve(MODELS['judge'],[],{'max_tokens':512})
        return result['id']
    except spending.SpendingBlocked:
        return None


def test_actual_processes_share_one_inflight_slot(tmp_path,monkeypatch):
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    cfg=setup(tmp_path,monkeypatch,max_calls=10,max_inflight=1)
    with ProcessPoolExecutor(max_workers=3,mp_context=multiprocessing.get_context('spawn')) as pool:
        results=list(pool.map(_isolated_reservation_worker,range(3)))
    assert sum(result is not None for result in results)==1
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==1


def test_old_frozen_code_cannot_resume_just_because_model_and_endpoint_match(tmp_path,monkeypatch):
    from industrial_agent.api_config import provenance
    from industrial_agent.audit import ROOT
    monkeypatch.syspath_prepend(str(ROOT/'scripts/industrial'))
    from frozen_resume import prepare
    old=provenance();old.pop('cost_guard_sha256')
    (tmp_path/'protocol.json').write_text(json.dumps({'api':old}))
    with pytest.raises(ValueError,match='old remote API protocol retired'):
        prepare(tmp_path,tmp_path/'unpack')
    assert not (tmp_path/'unpack').exists()


def test_program_summary_keeps_unknown_effects_and_avoids_internal_enums():
    from industrial_agent.efficiency import factual_summary
    text=factual_summary({'lifecycle':'COMPLETED','operations':{'op_a':'unknown'},'evidence':{},'handoff':{'status':'pending'}})
    assert '执行结果待核验' in text and '交接尚待接收' in text
    assert 'unknown' not in text and 'COMPLETED' not in text and '已修复' not in text
