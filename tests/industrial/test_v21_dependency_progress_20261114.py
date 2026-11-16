import copy
import itertools
import json
from pathlib import Path

import pytest

from industrial_agent.efficiency import LoopGuard, NoProgress
from industrial_agent.state.planning import bind_expert, bind_proposal, validate_provenance
from industrial_agent.state.protocol import record_evidence, business_changed
from industrial_agent.state.store import Store

ROOT=Path(__file__).resolve().parents[2]
TRACE=ROOT/'artifacts/industrial/data_diversity_revision_20261113/teacher_delay_pilot_v21_20261114/case_01/checkpoint/trace.jsonl'

class Snapshot:
    def __init__(self,state):self.state=copy.deepcopy(state)
    def load_task(self,task):return copy.deepcopy(self.state)
    def update_task(self,task,version,**fields):
        assert version==self.state['state_version']
        self.state.update({k:v for k,v in fields.items() if k not in {'event_id','event_kind'}})
        self.state['state_version']+=1

@pytest.mark.parametrize('order',list(itertools.permutations(range(3))))
def test_exact_v21_mixed_evidence_has_one_current_binding(order):
    trace=[json.loads(line) for line in TRACE.read_text().splitlines()]
    state=json.loads(trace[367]['messages'][-1]['content']);result=trace[366]['result']
    ids=[result['evidence_ids'][i] for i in order]
    node=bind_expert(Snapshot(state),'task','monitoring',{**result,'evidence_ids':ids})
    assert node['status']=='ready'
    assert node['business_versions']['SIM_CHILLER_01']==state['business_versions']['SIM_CHILLER_01']
    assert set(node['evidence_versions'])==set(ids)  # Historical sources remain bound.

@pytest.mark.parametrize('case',['old_only','new_external','no_known_current','explicit_old_context'])
def test_missing_current_or_external_change_cannot_authorize(tmp_path,case):
    store=Store(tmp_path/'state.sqlite',ephemeral=True);store.create_task('task','SIM_CHILLER_01',[])
    old=record_evidence(store,'task','sim_read_state','SIM_CHILLER_01','15',{'flow':20})
    new=record_evidence(store,'task','numeric_quality_stats','SIM_CHILLER_01','17',{'flow':100})
    ids=[old['id'],new['id']]
    if case=='old_only':ids=[old['id']]
    if case=='new_external':business_changed(store,'task','SIM_CHILLER_01','18')
    if case=='no_known_current':
        s=store.load_task('task');store.update_task('task',s['state_version'],event_id='forget-known-version',business_versions={})
    node=bind_expert(store,'task','monitoring',{'evidence_ids':ids},{'SIM_CHILLER_01':'15'} if case=='explicit_old_context' else None)
    assert node['status']=='stale'
    bind_proposal(store,'task','new-proposal',business_versions={})
    with pytest.raises(ValueError,match='stale'):validate_provenance(store.load_task('task'),'new-proposal')
    store.close()

def test_current_read_preserves_history_and_later_change_invalidates(tmp_path):
    store=Store(tmp_path/'state.sqlite',ephemeral=True);store.create_task('task','SIM_CHILLER_01',[])
    old=record_evidence(store,'task','sim_read_state','SIM_CHILLER_01','15',{'flow':20})
    new=record_evidence(store,'task','numeric_quality_stats','SIM_CHILLER_01','17',{'flow':100})
    bind_expert(store,'task','monitoring',{'evidence_ids':[new['id'],old['id']]})
    bind_proposal(store,'task','close',business_versions={'SIM_CHILLER_01':'17'})
    assert validate_provenance(store.load_task('task'),'close')
    assert store.load_task('task')['evidence'][old['id']]==old
    business_changed(store,'task','SIM_CHILLER_01','18')
    with pytest.raises(ValueError,match='stale'):validate_provenance(store.load_task('task'),'close')
    assert store.replay('task')==store.load_task('task');store.close()

def test_real_v21_dependency_refresh_is_progress_but_cycles_remain_bounded(tmp_path):
    trace=[json.loads(line) for line in TRACE.read_text().splitlines()]
    before=json.loads(trace[386]['messages'][-1]['content']);after=copy.deepcopy(before)
    refreshed=json.loads(trace[403]['messages'][-1]['content'])
    # Isolate the actual dependency change; do not credit new timestamps or prose.
    after['plan_nodes']=refreshed['plan_nodes']
    store=Store(tmp_path/'guard.sqlite',ephemeral=True);guard=LoopGuard(store)
    for _ in range(3):first=guard.before_model('expert:workorder',before,{})
    changed=guard.before_model('expert:workorder',after,{})
    assert first!=changed
    for _ in range(2):guard.before_model('expert:workorder',after,{})
    with pytest.raises(NoProgress):guard.before_model('expert:workorder',after,{})
    with pytest.raises(NoProgress):guard.before_model('expert:workorder',before,{})
    # Random new historical proposal IDs and narrative edits are not progress.
    variant=copy.deepcopy(after);variant['plan_nodes'].append({'id':'proposal:random','proposal_hash':'random','status':'ready'})
    variant['plan_nodes'][0]['invalidation_reason']='different prose'
    with pytest.raises(NoProgress):guard.before_model('expert:workorder',variant,{})
    store.close()
