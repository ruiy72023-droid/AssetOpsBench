import copy,json,sqlite3,uuid
from pathlib import Path
import pytest
from industrial_agent.state.store import Store
from industrial_agent.state.protocol import record_evidence,merge_expert,business_changed
from industrial_agent.state.planning import bind_proposal,validate_provenance
from industrial_agent.state.field_dependencies_20261118 import VERSION,decision_guard,guard_key
from industrial_agent.environment.approved_plan import build_plan,grant_plan

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/'artifacts/industrial/normal_primary_20261117/base9_readiness_4b_direct_v1/case_02/checkpoint/state.sqlite'
ASSET='SIM_CHILLER_01'

@pytest.fixture
def actual():
    with sqlite3.connect('file:'+str(SOURCE)+'?mode=ro',uri=True) as db:
        snapshots=[]
        for v in [169,171]:
            snapshots.append(json.loads(db.execute('select payload_json from task_events where state_version=?',(v,)).fetchone()[0])['snapshot'])
    return snapshots

@pytest.fixture
def store(tmp_path):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.candidate_dependency_policy=VERSION
    s.create_task('task',ASSET,['sim_stop','sim_inspect']);yield s;s.close()

def old_document(actual):return actual[0]['evidence']['e_fe805d013c3b15d77991ca29']['content']
def new_document(actual):return actual[1]['evidence']['e_fe805d013c3b15d77991ca29']['content']
def observe(s,document):return record_evidence(s,'task','sim_read_state',ASSET,document['_rev'],document)

def setup(s,actual):
    remap={}
    for eid,e in actual[0]['evidence'].items():
        new=record_evidence(s,'task',e['source_tool'],e['source_id'],e['source_version'],e['content'],
            observation=old_document(actual) if e['source_tool']=='numeric_quality_stats' else None,
            applicability=e['applicability'],quality=e['quality'],unit=e['unit'])
        remap[eid]=new['id']
    def replace(x):
        if isinstance(x,str):return remap.get(x,x)
        if isinstance(x,list):return [replace(v) for v in x]
        if isinstance(x,dict):return {k:replace(v) for k,v in x.items()}
        return x
    for role in ['monitoring','knowledge']:
        result=replace(actual[0]['expert_results'][role]);merge_expert(s,'task',role,result,s.load_task('task')['state_version'])
    return remap

def nodes(s):return {n['id']:n for n in s.load_task('task')['plan_nodes']}

def test_exact_real_15_to_20_transition_preserves_candidate_sources_and_new_plan_can_be_approved(store,actual):
    remap=setup(store,actual);before=copy.deepcopy(store.load_task('task'));e=observe(store,new_document(actual));after=store.load_task('task')
    assert all(nodes(store)[n]['status']=='ready' for n in ['expert:monitoring','expert:knowledge'])
    assert after['expert_results']==before['expert_results']  # No regenerated report.
    for key,value in before['evidence'].items():assert after['evidence'][key]==value
    assert e['id']!=remap['e_fe805d013c3b15d77991ca29']
    assert after['business_versions'][guard_key(ASSET)]==decision_guard(new_document(actual))
    p=build_plan(ASSET,new_document(actual)['_rev'],[{'action':'sim_stop','arguments':{}},{'action':'sim_inspect','arguments':{'inspection':'condenser'}}])
    st=store.load_task('task');store.update_task('task',st['state_version'],event_id='new-plan',approved_plan=p)
    bind_proposal(store,'task',p['hash'],business_versions={ASSET:p['initial_rev']})
    merge_expert(store,'task','workorder',{'asset_id':ASSET,'summary':'Draft only.','evidence_ids':[e['id']]},store.load_task('task')['state_version'],produced_proposal_hashes={p['hash']})
    assert validate_provenance(store.load_task('task'),p['hash'])
    assert store.load_task('task')['plan_approval'] is None
    assert store.replay('task')==store.load_task('task')

@pytest.mark.parametrize('change',['flow','quality','mode','setpoint','alarm','equipment','configuration','intermediate_change'])
def test_material_changes_invalidate_relevant_candidate_reports(store,actual,change):
    setup(store,actual);doc=copy.deepcopy(new_document(actual));doc['_rev']='changed-'+change
    if change=='flow':doc['observations'][-1]['flow']=100
    elif change=='quality':doc['observations'][-1]['quality']='missing'
    elif change=='mode':doc['operating_mode']='STOPPED'
    elif change=='setpoint':doc['parameters']['temperature_setpoint']=9
    elif change=='alarm':doc['alarms']=[]
    elif change=='equipment':doc['equipment']['manual_revision']='09'
    elif change=='configuration':doc['configuration_version']=2
    else:doc['observations'][-4]['flow']=100
    observe(store,doc)
    assert nodes(store)['expert:monitoring']['status']=='stale'
    assert nodes(store)['expert:knowledge']['status']=='stale'
    assert any(h['status']=='stale' for h in store.load_task('task')['hypotheses'])


def test_manual_revision_change_still_invalidates_sources(store,actual):
    setup(store,actual);old=actual[0]['evidence']['e_05194e1420abaa296e1203eb'];c=copy.deepcopy(old['content']);c['original_text']='Changed source original.'
    record_evidence(store,'task',old['source_tool'],old['source_id'],'new-manual-version',c)
    assert nodes(store)['expert:knowledge']['status']=='stale'


def test_passive_time_never_rebases_or_revives_an_approved_plan(store,actual):
    setup(store,actual);doc=old_document(actual);p=build_plan(ASSET,doc['_rev'],[{'action':'sim_stop','arguments':{}}])
    st=store.load_task('task');store.update_task('task',st['state_version'],event_id='old-plan',approved_plan=p)
    bind_proposal(store,'task',p['hash'],business_versions={ASSET:p['initial_rev']});grant_plan(store,'task',p,principal='SCRIPTED_TEST_ONLY')
    observe(store,new_document(actual));st=store.load_task('task')
    assert nodes(store)['expert:monitoring']['status']=='ready'
    assert st['approved_plan']==p and st['plan_approval']['revoked']
    with pytest.raises(ValueError,match='stale'):validate_provenance(st,p['hash'])


def test_certificate_and_execution_reports_remain_exact_revision_bound(store,actual):
    setup(store,actual);doc=old_document(actual)
    e=record_evidence(store,'task','verify_feedback',ASSET,doc['_rev'],{'effect':'not_restored','certificate_id':None})
    merge_expert(store,'task','monitoring',{'asset_id':ASSET,'summary':'Real verification, not a recovery claim.','evidence_ids':[e['id']]},store.load_task('task')['state_version'])
    observe(store,new_document(actual))
    assert nodes(store)['expert:monitoring']['status']=='stale'


def test_clock_reversal_and_same_revision_conflict_are_not_compatible(store,actual):
    observe(store,old_document(actual));back=copy.deepcopy(old_document(actual));back['_rev']='rewind';back['simulation_time']=1
    with pytest.raises(ValueError,match='clock regressed'):observe(store,back)
    conflict=copy.deepcopy(old_document(actual));conflict['parameters']['temperature_setpoint']=9
    with pytest.raises(ValueError,match='conflicting content'):observe(store,conflict)


def test_manual_only_advice_ignores_measurement_changes_but_not_applicability(store,actual):
    from industrial_agent.state.field_dependencies_20261118 import applicability_key,applicability_guard
    remap=setup(store,actual);old=old_document(actual)
    report={'asset_id':ASSET,'summary':'Manual-only candidate checks.','evidence_ids':[remap['e_05194e1420abaa296e1203eb']]}
    context={guard_key(ASSET):decision_guard(old),applicability_key(ASSET):applicability_guard(old)}
    merge_expert(store,'task','knowledge',report,store.load_task('task')['state_version'],context)
    doc=copy.deepcopy(new_document(actual));doc['observations'][-1]['flow']=100;doc['_rev']='measurement-changed'
    observe(store,doc);assert nodes(store)['expert:knowledge']['status']=='ready'
    doc2=copy.deepcopy(doc);doc2['equipment']['manual_revision']='09';doc2['_rev']='applicability-changed'
    observe(store,doc2);assert nodes(store)['expert:knowledge']['status']=='stale'
