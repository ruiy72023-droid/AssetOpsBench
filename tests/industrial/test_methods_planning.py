import json
import pytest

from industrial_agent.methods import Methods
from industrial_agent.schemas import Action
from industrial_agent.state.store import Store
from industrial_agent.state.protocol import record_evidence, business_changed
from industrial_agent.state.planning import register_node, affected_nodes, evidence_version


@pytest.mark.parametrize('changed_during_delegation',[False,True])
def test_new_proposal_binds_producing_handoff_without_reviving_old_proposals(tmp_path,changed_during_delegation):
    from industrial_agent.state.protocol import merge_expert
    from industrial_agent.state.planning import bind_proposal,validate_provenance
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',['close_workorder'])
    business_changed(s,'task','wo:1','r1')
    result={'asset_id':'SIM_CHILLER_01','summary':'current workorder read'}
    merge_expert(s,'task','workorder',result,s.load_task('task')['state_version'],{'wo:1':'r1'})
    bind_proposal(s,'task','historical',business_versions={'wo:1':'r1'})
    business_changed(s,'task','wo:1','r2')
    state=s.load_task('task')
    s.update_task('task',state['state_version'],event_id='new-proposal',proposal={'hash':'new'})
    bind_proposal(s,'task','new',business_versions={'wo:1':'r2'})
    assert next(n for n in s.load_task('task')['plan_nodes'] if n['id']=='proposal:new')['status']=='stale'
    # A normal refresh alone must NOT rehabilitate either old proposal.
    merge_expert(s,'task','workorder',result,s.load_task('task')['state_version'],{'wo:1':'r2'})
    with pytest.raises(ValueError,match='stale'):validate_provenance(s.load_task('task'),'new')
    if changed_during_delegation:business_changed(s,'task','wo:1','r3')
    merge_expert(s,'task','workorder',result,s.load_task('task')['state_version'],
                 {'wo:1':'r3' if changed_during_delegation else 'r2'},produced_proposal_hashes={'new'})
    if changed_during_delegation:
        with pytest.raises(ValueError,match='stale'):validate_provenance(s.load_task('task'),'new')
    else:assert validate_provenance(s.load_task('task'),'new')
    with pytest.raises(ValueError,match='stale'):validate_provenance(s.load_task('task'),'historical')
    assert s.replay('task')==s.load_task('task');s.close()


def test_dependency_modes_and_cycle_rejection(tmp_path):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(s,'task','read','telemetry','v1',{'flow':20})
    register_node(s,'task',node_id='monitor',action='delegate_monitoring',evidence_ids=[e['id']])
    register_node(s,'task',node_id='plan',action='maintain',dependencies=['monitor'],business_versions={'SIM_CHILLER_01':'rev1'})
    register_node(s,'task',node_id='manual',action='read_manual')
    nodes=s.load_task('task')['plan_nodes']
    assert nodes[0]['evidence_versions'][e['id']]==evidence_version(e)
    assert affected_nodes(nodes,{'monitor'},'local')=={'monitor','plan'}
    assert affected_nodes(nodes,{'monitor'},'full')=={'monitor','plan','manual'}
    assert affected_nodes(nodes,{'monitor'},'none')==set()
    with pytest.raises(ValueError,match='cyclic'):register_node(s,'task',node_id='monitor',action='read',dependencies=['plan'])
    with pytest.raises(ValueError,match='missing evidence'):register_node(s,'task',node_id='bad',action='read',evidence_ids=['invented'])
    s.close()


@pytest.mark.parametrize('mode,expected',[('local',['stale','stale','ready']),('full',['stale']*3),('none',['ready']*3)])
def test_changes_have_real_mode_specific_propagation(tmp_path,mode,expected):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.dependency_mode=mode
    s.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(s,'task','read','telemetry','1',{'flow':20})
    register_node(s,'task',node_id='read',action='read',evidence_ids=[e['id']])
    register_node(s,'task',node_id='plan',action='plan',dependencies=['read'])
    register_node(s,'task',node_id='other',action='catalog')
    record_evidence(s,'task','read','telemetry','2',{'flow':40})
    assert [n['status'] for n in s.load_task('task')['plan_nodes']]==expected
    assert s.replay('task')==s.load_task('task')
    s.close()


def test_unknown_ablation_does_not_falsely_mark_failure():
    original={'operations':{'op1':'unknown'},'operation_details':[{'operation_id':'op1','status':'submitted','verification_evidence':{'private':1}}], 'plan_nodes':[{'id':'p'}]}
    m=Methods(False,'none');v=m.view(original)
    assert v['operations']['op1']=='unresolved' and original['operations']['op1']=='unknown'
    assert v['operation_details'][0]=={'operation_id':'op1','status':'unresolved'}
    assert v['plan_nodes']==[]
    assert 'verify_operation' not in m.action_schema(Action.model_json_schema())['properties']['action']['enum']
    assert 'verify_operation' in Action.model_json_schema()['properties']['action']['enum']


def test_read_verification_preserves_trusted_no_effect_and_retry_identity():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.gateway.workorders import CouchWorkorders
    from industrial_agent.gateway.dispatcher import Gateway,proposal,approve
    from industrial_agent.environment.faults import FaultAdapter
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',['create_workorder'])
    p=proposal('SIM_CHILLER_01','create_workorder',{'site_id':'MAIN','description':'inspect'})
    state=s.load_task('task');s.update_task('task',state['state_version'],event_id='grant',proposal=p,approval=approve(p))
    wo=CouchWorkorders(env.run_id);adapter=FaultAdapter(wo,env.root/'no_send.json',action='create_workorder',event='before_send')
    g=Gateway(s,adapter)
    try:
        op=g.prepare('task','create');first=g.submit(op['operation_id'])
        assert first['status']=='failed'
        verified=g.verify(op['operation_id']);assert verified['status']=='failed'
        assert json.loads(verified['verification_json'])['terminal_no_effect']
        retried=g.retry(op['operation_id']);assert retried['status']=='succeeded' and retried['operation_id']==op['operation_id']
        assert len(wo.read(retried['target_id'])['industrial_operations'])==1
    finally:g.close();wo.close();s.close();sim.close()


def test_expert_nodes_bind_device_and_configuration_separately(tmp_path):
    from industrial_agent.state.protocol import merge_expert
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    e=record_evidence(s,'task','sim_read_state','SIM_CHILLER_01','rev1',{'flow':20})
    merge_expert(s,'task','monitoring',{'asset_id':'SIM_CHILLER_01','summary':'actual flow','evidence_ids':[e['id']]},s.load_task('task')['state_version'])
    merge_expert(s,'task','knowledge',{'asset_id':'SIM_CHILLER_01','summary':'manual candidate','evidence_ids':[]},s.load_task('task')['state_version'],{'SIM_CHILLER_01:configuration':'1'})
    business_changed(s,'task','SIM_CHILLER_01','rev2')
    nodes={n['id']:n for n in s.load_task('task')['plan_nodes']}
    assert nodes['expert:monitoring']['status']=='stale' and nodes['expert:knowledge']['status']=='ready'
    business_changed(s,'task','SIM_CHILLER_01:configuration','2')
    assert all(n['status']=='stale' for n in s.load_task('task')['plan_nodes'])
    merge_expert(s,'task','knowledge',{'asset_id':'SIM_CHILLER_01','summary':'old result must remain stale'},s.load_task('task')['state_version'],{'SIM_CHILLER_01:configuration':'1'})
    assert s.load_task('task')['plan_nodes'][1]['status']=='stale'
    s.close()


def test_all_variants_share_final_provenance_checks_and_parent_staleness(tmp_path):
    from industrial_agent.state.planning import validate_provenance
    for mode in ('none','full','local'):
        s=Store(tmp_path/(mode+'.sqlite'),ephemeral=True);s.dependency_mode=mode;s.create_task('task','SIM_CHILLER_01',[])
        e=record_evidence(s,'task','read','telemetry','1',{'flow':20})
        register_node(s,'task',node_id='read',action='read',evidence_ids=[e['id']])
        register_node(s,'task',node_id='p',action='plan',dependencies=['read'],proposal_hash='hash')
        validate_provenance(s.load_task('task'),'hash')
        record_evidence(s,'task','read','telemetry','2',{'flow':30})
        with pytest.raises(ValueError,match='stale'):validate_provenance(s.load_task('task'),'hash')
        s.close()


def test_approved_own_progress_read_preserves_parent_but_external_change_revokes():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.environment.approved_plan import build_plan,grant_plan,run_approved_plan
    from industrial_agent.gateway.dispatcher import Gateway
    from industrial_agent.state.planning import bind_proposal
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',['sim_stop','sim_inspect'])
    initial=sim.public_state('SIM_CHILLER_01')
    e=record_evidence(s,'task','sim_read_state','SIM_CHILLER_01',initial['_rev'],initial)
    register_node(s,'task',node_id='monitor',action='read',evidence_ids=[e['id']])
    plan=build_plan('SIM_CHILLER_01',initial['_rev'],[{'action':'sim_stop','arguments':{}}])
    bind_proposal(s,'task',plan['hash'],business_versions={'SIM_CHILLER_01':initial['_rev']})
    grant_plan(s,'task',plan,principal='synthetic_user')
    g=Gateway(s,sim)
    try:assert run_approved_plan(s,g,'task')['execution']=='applied'
    finally:g.close()
    current=sim.public_state('SIM_CHILLER_01')
    record_evidence(s,'task','sim_read_state','SIM_CHILLER_01',current['_rev'],current)
    assert not s.load_task('task')['plan_approval']['revoked']
    business_changed(s,'task','SIM_CHILLER_01','external_revision')
    assert s.load_task('task')['plan_approval']['revoked']
    s.close();sim.close()


def test_create_schema_disallows_asset_id_as_workorder_target():
    from industrial_agent.runtime import TOOLS
    from jsonschema import validate,ValidationError
    schema=next(t['function']['parameters'] for t in TOOLS['workorder'] if t['function']['name']=='propose_workorder')
    payload={'action':'create_workorder','arguments':{'site_id':'MAIN','description':'inspect'},'target_id':None}
    validate(payload,schema)
    payload['target_id']='SIM_CHILLER_01'
    with pytest.raises(ValidationError):validate(payload,schema)


def test_structured_public_bootstrap_does_not_call_or_expose_private_labels():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    from industrial_agent.backends import ScriptedBackend
    env,s,sim=new_env();s.close();sim.close()
    providers={role:ScriptedBackend([],env.root/(role+'.scripted.jsonl')) for role in ('coordinator','monitoring','knowledge','workorder')}
    r=Runtime(env.run_id,providers=providers)
    try:
        message='读取SIM_CHILLER_01，禁止写入。'
        r.bootstrap_task(message,'query',[],structured_intent={'asset_id':'SIM_CHILLER_01','goal':message,'kind':'query','constraints':['synthetic_only']})
        assert providers['coordinator'].calls==0
        view=r.public_state();assert view['goal']==message
        assert 'responds_to_cleaning' not in json.dumps(view)
        assert 'inspection_finding' not in json.dumps(view)
    finally:r.close()


def test_document_ranking_changes_do_not_invalidate_source_evidence(tmp_path):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    content={'id':'doc','original_text':'source exact','content_hash':'source_hash','bm25_score':1.,'reranker_score':.9,'retrieval_ranks':{'bm25':1}}
    first=record_evidence(s,'task','search_fault_docs','doc','source_hash',content)
    register_node(s,'task',node_id='knowledge',action='read',evidence_ids=[first['id']])
    second=record_evidence(s,'task','search_fault_docs','doc','source_hash',{**content,'bm25_score':2.,'reranker_score':.8,'retrieval_ranks':{'bm25':2}})
    assert first['content_hash']==second['content_hash'] and s.load_task('task')['plan_nodes'][0]['status']=='ready'
    from industrial_agent.state.evidence_content import retrieval_metadata
    assert 'bm25_score' not in second['content'] and second == first
    assert retrieval_metadata({**content,'bm25_score':2.})['bm25_score']==2.
    s.close()


def test_summary_bound_and_lossless_expert_readback():
    from pydantic import ValidationError
    from industrial_agent.schemas import ExpertResult
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime
    from industrial_agent.state.protocol import merge_expert
    with pytest.raises(ValidationError):ExpertResult(asset_id='SIM_CHILLER_01',summary='x'*1201)
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    full={'asset_id':'SIM_CHILLER_01','summary':'Short navigation','proposal':{'draft':'full detail '*1000},'execution':{'status':'no writes'}}
    merge_expert(s,'task','workorder',full,s.load_task('task')['state_version'])
    env._write(env.root/'task_spec.json',{'kind':'draft','message':'draft only','permissions':[]});s.close();sim.close()
    r=Runtime(env.run_id)
    try:
        view=r.public_state();assert 'proposal' not in view['expert_results']['workorder']
        assert r.state()['expert_results']['workorder']['proposal']==full['proposal']
        v=r.state()['state_version']
        r.dispatch(Action(task_id='task',state_version=v,action='read_expert_result',expert_role='workorder',result_field='proposal'),v)
        assert r.public_state()['context_supplement']['content']==full['proposal']
    finally:r.close()


def test_rejected_model_output_with_reported_usage_is_not_unknown(tmp_path):
    from industrial_agent.budget import Meter
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    class Invalid:
        max_tokens=8192
        last_usage={'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}
        def chat(self,*args,**kwargs):raise ValueError('length')
    with pytest.raises(ValueError):Meter(s,'task').chat(Invalid(),[{'role':'user','content':'x'}])
    assert s.load_task('task')['budget']['tokens']==30 and s.load_task('task')['budget']['unknown_usage_calls']==0
    s.close()


def test_unrelated_stale_node_does_not_revoke_current_approval(tmp_path):
    from industrial_agent.gateway.dispatcher import proposal,approve
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',['create_workorder'])
    related=record_evidence(s,'task','read','related','1',{'value':1})
    unrelated=record_evidence(s,'task','read','unrelated','1',{'value':1})
    register_node(s,'task',node_id='related',action='read',evidence_ids=[related['id']])
    register_node(s,'task',node_id='unrelated',action='read',evidence_ids=[unrelated['id']])
    p=proposal('SIM_CHILLER_01','create_workorder',{'site_id':'MAIN','description':'inspect'})
    register_node(s,'task',node_id='active',action='create',dependencies=['related'],proposal_hash=p['hash'])
    state=s.load_task('task');s.update_task('task',state['state_version'],event_id='grant',proposal=p,approval=approve(p))
    record_evidence(s,'task','read','unrelated','2',{'value':2})
    assert not s.load_task('task')['approval']['revoked']
    record_evidence(s,'task','read','related','2',{'value':2})
    assert s.load_task('task')['approval']['revoked']
    s.close()


def test_external_scene_replay_after_post_commit_failure_has_one_effect():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.environment.events import SceneEvents
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    spec=json.loads((env.root/'private_scenario.json').read_text());spec['events']=[{'id':'external_once','kind':'external_device_change','trigger':'ready','changes':{'parameters':{'temperature_setpoint':8.0}}}];env._write(env.root/'private_scenario.json',spec)
    initial=sim.public_state('SIM_CHILLER_01');write=env._write
    def fail_ledger(path,value):
        if path.name=='events.json':raise OSError('synthetic crash before event ledger acknowledgement')
        return write(path,value)
    env._write=fail_ledger
    with pytest.raises(OSError):SceneEvents(env,s,sim,lambda *a,**k:None).trigger('ready')
    first=sim.public_state('SIM_CHILLER_01');env._write=write
    SceneEvents(env,s,sim,lambda *a,**k:None).trigger('ready')
    latest=sim.public_state('SIM_CHILLER_01')
    assert first['configuration_version']==initial['configuration_version']+1
    assert latest['_rev']==first['_rev'] and latest['state_version']==first['state_version']
    assert 'applied_scene_events' not in latest
    s.close();sim.close()


def test_none_hides_invalidation_and_full_redoes_even_unrelated_changed_evidence(tmp_path):
    for mode in ('none','full','local'):
        s=Store(tmp_path/(mode+'.sqlite'),ephemeral=True);s.dependency_mode=mode;s.create_task('task','SIM_CHILLER_01',[])
        e=record_evidence(s,'task','read','one','1',{'value':1})
        other=record_evidence(s,'task','read','other','1',{'value':1})
        register_node(s,'task',node_id='one',action='read',evidence_ids=[e['id']])
        state=s.load_task('task');s.update_task('task',state['state_version'],event_id='hyp',hypotheses=[{'id':'h','claim':'candidate','support_ids':[e['id']]}])
        record_evidence(s,'task','read','other','2',{'value':2})
        assert s.load_task('task')['plan_nodes'][0]['status']==('stale' if mode=='full' else 'ready')
        record_evidence(s,'task','read','one','2',{'value':2})
        assert s.load_task('task')['hypotheses'][0]['status']==('candidate' if mode=='none' else 'stale')
        s.close()


def test_unknown_ablation_keeps_failed_no_effect_proof_and_other_unknowns():
    view=Methods(False).view({'operations':{'op':'failed'},'operation_details':[{'operation_id':'op','status':'failed','verification_evidence':{'terminal_no_effect':True}}], 'evidence':{'quality':'unknown'},'handoff':{'status':'pending'}})
    assert view['operation_details'][0]['verification_evidence']['terminal_no_effect']
    assert view['evidence']['quality']=='unknown' and view['handoff']['status']=='pending'


def test_known_accepted_own_step_read_does_not_revoke_parent_approval():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.environment.approved_plan import build_plan,grant_plan,run_approved_plan
    from industrial_agent.gateway.dispatcher import Gateway
    env,s,sim=new_env(delay_ticks=2);s.create_task('task','SIM_CHILLER_01',['sim_stop'])
    initial=sim.public_state('SIM_CHILLER_01');record_evidence(s,'task','sim_read_state','SIM_CHILLER_01',initial['_rev'],initial)
    plan=build_plan('SIM_CHILLER_01',initial['_rev'],[{'action':'sim_stop','arguments':{}}]);grant_plan(s,'task',plan,principal='synthetic_user')
    g=Gateway(s,sim)
    try:result=run_approved_plan(s,g,'task')
    finally:g.close()
    assert result['execution']=='submitted'
    current=sim.public_state('SIM_CHILLER_01');record_evidence(s,'task','sim_read_state','SIM_CHILLER_01',current['_rev'],current)
    assert not s.load_task('task')['plan_approval']['revoked']
    s.close();sim.close()


def test_delayed_control_cannot_adopt_intervening_configuration_for_next_step():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.environment.approved_plan import build_plan,grant_plan,run_approved_plan
    from industrial_agent.gateway.dispatcher import Gateway
    from industrial_agent.state.store import Conflict
    from urllib.parse import quote
    env,s,sim=new_env(delay_ticks=2);s.create_task('task','SIM_CHILLER_01',['sim_stop','sim_inspect'])
    initial=sim.public_state('SIM_CHILLER_01');plan=build_plan('SIM_CHILLER_01',initial['_rev'],[{'action':'sim_stop','arguments':{}},{'action':'sim_inspect','arguments':{'inspection':'condenser'}}]);grant_plan(s,'task',plan,principal='synthetic_user')
    g=Gateway(s,sim)
    try:
        result=run_approved_plan(s,g,'task');assert result['execution']=='submitted'
        doc=sim.read('SIM_CHILLER_01');doc['configuration_version']+=1;doc['state_version']+=1;doc['parameters']['temperature_setpoint']=8.
        sim.client.put(quote(doc['_id'],safe=''),json=doc).raise_for_status()
        sim.advance('SIM_CHILLER_01',ticks=2,event_id='apply_after_external_configuration')
        assert g.verify(result['operation_id'])['status']=='succeeded'
        with pytest.raises(Conflict,match='configuration changed between'):run_approved_plan(s,g,'task')
        raw=sim.read('SIM_CHILLER_01')
        assert sum(r['action']=='sim_stop' and r['execution_status']=='applied' for r in raw['industrial_operations'].values())==1
        assert not any(r['action']=='sim_inspect' for r in raw['industrial_operations'].values())
    finally:g.close();s.close();sim.close()


def test_inspection_persists_canonical_fact_not_arbitrary_causal_prose():
    from tests.industrial.test_continuation import new_env,execute
    from industrial_agent.state.protocol import merge_expert
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',['sim_stop','sim_inspect'])
    execute(s,sim,'sim_stop',{},'SIM_CHILLER_01')
    op,_=execute(s,sim,'sim_inspect',{'inspection':'condenser'},'SIM_CHILLER_01')
    receipt=sim.get_operation('SIM_CHILLER_01',op['operation_id']);finding=receipt['inspection_result']
    e=record_evidence(s,'task','sim_get_operation',op['operation_id'],str(receipt['after_version']),receipt)
    h={'id':'verified','claim':'Unrelated pump failure is confirmed','verification_code':finding['finding_code'],'status':'verified_synthetic','support_ids':[e['id']]}
    result={'asset_id':'SIM_CHILLER_01','summary':'Inspection result','evidence_ids':[e['id']],'hypotheses':[h]}
    merge_expert(s,'task','knowledge',result,s.load_task('task')['state_version'])
    saved=s.load_task('task')['hypotheses'][0]
    assert saved['claim']==finding['verified_claim'] and 'Unrelated pump' not in saved['claim']
    assert saved['verification_code']==finding['finding_code']
    wrong={**result,'hypotheses':[{**h,'id':'wrong','verification_code':'SYN_LOW_UPSTREAM_SUPPLY'}]}
    with pytest.raises(ValueError,match='matching verification_code'):
        merge_expert(s,'task','knowledge',wrong,s.load_task('task')['state_version'])
    h['claim']=finding['verified_claim'];merge_expert(s,'task','knowledge',result,s.load_task('task')['state_version'])
    assert s.load_task('task')['hypotheses'][0]['status']=='verified_synthetic'
    s.close();sim.close()


def test_expert_tools_follow_task_scope_without_mutating_global_schemas():
    from tests.industrial.test_continuation import new_env
    from industrial_agent.runtime import Runtime,TOOLS
    env,s,sim=new_env();s.create_task('task','SIM_CHILLER_01',[])
    env._write(env.root/'task_spec.json',{'kind':'draft','message':'draft only','permissions':[]});s.close();sim.close()
    r=Runtime(env.run_id)
    try:
        names=[t['function']['name'] for t in r.expert_tools('workorder')]
        assert not any(n.startswith(('propose_','execute_')) for n in names)
        state=r.state();r.store.update_task('task',state['state_version'],event_id='scope',permissions=['create_workorder'])
        tools=r.expert_tools('workorder');names=[t['function']['name'] for t in tools]
        assert 'propose_workorder' in names and 'propose_control_plan' not in names and 'execute_workorder' not in names
        schema=next(t['function']['parameters'] for t in tools if t['function']['name']=='propose_workorder')
        assert schema['properties']['action']['const']=='create_workorder' and 'oneOf' not in schema
        assert len(next(t['function']['parameters']['oneOf'] for t in TOOLS['workorder'] if t['function']['name']=='propose_workorder'))>1
    finally:r.close()


def test_missing_applicability_result_is_persisted_as_evidence_without_fake_document():
    from industrial_agent.environment.run import RunEnvironment
    from industrial_agent.runtime import Runtime
    import uuid
    env=RunEnvironment('env_rag_contract_'+uuid.uuid4().hex[:10])
    s,sim=env.initialize({'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':17,'responds_to_cleaning':True,'inspection_finding':'synthetic fouling','delay_ticks':0,'equipment_override':{'controller':None}})
    s.create_task('task','SIM_CHILLER_01',[]);env._write(env.root/'task_spec.json',{'kind':'query','message':'check applicability','permissions':[]});s.close();sim.close()
    class NoMatchContract:
        def search(self,asset,query):
            assert asset['controller'] is None
            return {'status':'APPLICABILITY_UNCONFIRMED','evidence':[],'missing_conditions':['controller'],'answer_status':'NOT_VERIFIED'}
    r=Runtime(env.run_id,rag=NoMatchContract())
    try:
        result=r.execute_tool('knowledge','search_fault_docs',{'query':'manual applicability'})
        e=r.state()['evidence'][result['evidence_id']]
        assert e['source_tool']=='search_fault_docs_result' and e['content']['asset_configuration']['controller'] is None
        assert not result['evidence'] and e['content']['status']=='APPLICABILITY_UNCONFIRMED'
        assert r.state()['budget']['api_calls']==0
    finally:r.close()
