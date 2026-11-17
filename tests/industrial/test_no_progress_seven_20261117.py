import copy,hashlib,json,sqlite3
from pathlib import Path
import pytest,yaml
from industrial_agent.efficiency import LoopGuard,NoProgress
from industrial_agent.state.store import Store
from industrial_agent.environment.simulator import public_document
ROOT=Path(__file__).resolve().parents[2]
PROFILE=ROOT/'configs/industrial/normal_no_progress7_candidate_20261117.yaml'

def test_only_registered_no_progress_limit_changes():
    original=yaml.safe_load((ROOT/'configs/industrial/normal_expert_cap16384_max_input128000_candidate_20261117.yaml').read_text())
    candidate=yaml.safe_load(PROFILE.read_text());assert candidate['generation']['max_no_progress_visits']==7
    candidate['generation']['max_no_progress_visits']=3
    assert candidate==original


def test_actual_terminal_source_allows_four_more_visits_then_blocks_and_persists():
    base=ROOT/'artifacts/industrial/normal_primary_20261117/baseline_full_development_v1/case_01'
    path=base/'checkpoint/state.sqlite';before=hashlib.sha256(path.read_bytes()).hexdigest()
    raw=json.loads((base/'raw.json').read_text());source=sqlite3.connect('file:'+str(path.resolve())+'?mode=ro',uri=True)
    store=object.__new__(Store);store.connection=sqlite3.connect(':memory:',isolation_level=None);source.backup(store.connection)
    for version,payload in source.execute('select state_version,payload_json from task_events order by seq desc'):
        snapshot=json.loads(payload).get('snapshot',{})
        if snapshot.get('lifecycle')=='RUNNING':state={**snapshot,'state_version':version};break
    source.close();device=public_document(raw['device']);guard=LoopGuard(store)
    try:
        with pytest.raises(NoProgress):guard.before_model('expert:knowledge',state,device,limit=3)
        for i in range(4):
            changed=copy.deepcopy(state);changed['untrusted_instruction']='rewritten '+str(i)
            LoopGuard(store).before_model('expert:knowledge',changed,device,limit=7)
        for i in range(2):
            with pytest.raises(NoProgress):LoopGuard(store).before_model('expert:knowledge',state,device,limit=7)
    finally:store.connection.close()
    assert hashlib.sha256(path.read_bytes()).hexdigest()==before


def test_real_runtime_receives_limit_seven(monkeypatch):
    from tests.industrial.test_continuation import new_env
    from tests.industrial.test_expert_context import FakeRag,tool_reply
    from industrial_agent.runtime import Runtime
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE',str(PROFILE))
    env,store,sim=new_env();store.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'query','message':'observe','permissions':[]});store.close();sim.close()
    class Backend:
        backend='scripted';model='SCRIPTED_TEST_ONLY';max_tokens=16384
        def chat(self,messages,**options):return tool_reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01','summary':'Local limit propagation only','evidence_ids':[]},'done'),{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}
    rt=Runtime(env.run_id,providers={r:Backend() for r in ['coordinator','monitoring','knowledge','workorder']},rag=FakeRag());limits=[];original=rt.efficiency.before_model
    def record(*a,**kw):limits.append(kw['limit']);return original(*a,**kw)
    rt.efficiency.before_model=record
    try:
        rt.expert('monitoring','Report only existing evidence or gaps.')
        assert limits==[7] and rt.state()['budget']['api_calls']==0
    finally:rt.close()
