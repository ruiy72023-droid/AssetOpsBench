"""Regress v3 real failures with isolated real services and scripted decisions."""
import copy
import json
import pytest
from jsonschema import Draft202012Validator, ValidationError

from industrial_agent.budget import BudgetExhausted
from industrial_agent.state.store import Conflict, digest
from industrial_agent.state.protocol import record_evidence
from industrial_agent.system_agents.contracts import ToolContractError
from industrial_agent.system_agents.graph import SystemAgents, COORDINATOR_PROMPT
from test_system_agents import session, reply, QUERY, draft_inspection, submit
from test_v3_contracts import backend


def test_repeated_queries_keep_published_version_readable_and_metadata_separate(session):
    domain, _, providers = session
    original = domain.rt.rag
    class DifferentQueryScores:
        calls = 0
        def search(self, asset, query):
            self.calls += 1
            result = original.search(asset, query)
            for item in result['evidence']:
                item['project_lexical_overlap'] = 4 - self.calls
                item['reranker_score'] = .9 / self.calls
            return result
    domain.rt.rag = DifferentQueryScores()
    domain.begin_expert('knowledge')
    a = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY})['evidence'][0]
    old = copy.deepcopy(domain.rt.state()['evidence'][a['evidence_id']])
    b = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY + ' second'})['evidence'][0]
    assert a['read_reference'] == b['read_reference'] and a['evidence_hash'] == b['evidence_hash']
    assert a['project_lexical_overlap'] == 3 and b['project_lexical_overlap'] == 2
    assert domain.rt.state()['evidence'][a['evidence_id']] == old
    assert 'project_lexical_overlap' not in old['content']
    retrievals = [e for e in domain.rt.state()['evidence'].values() if e['source_tool'] == 'search_fault_docs_result']
    metadata={e['content']['query']:e['content']['matches'][0]['retrieval_metadata']['project_lexical_overlap'] for e in retrievals}
    assert metadata == {QUERY:3, QUERY+' second':2}
    model = backend(domain, providers, 'knowledge', [reply('read_evidence', a['read_reference']),
        reply('submit_expert_result', {'asset_id':'SIM_CHILLER_01','summary':'Actually read the immutable original.', 'evidence_ids':[a['evidence_id']]})])
    graph = SystemAgents(domain)
    try:
        assert graph.expert('knowledge', 'Read the first published reference')['expert_result_accepted']
        assert model.calls == 2
    finally:
        graph.close()


def test_real_source_change_invalidates_current_use_but_preserves_old_snapshot(session):
    domain, _, providers = session
    domain.begin_expert('knowledge')
    a = domain.expert_tool('knowledge', 'search_fault_docs', {'query':QUERY})['evidence'][0]
    reference = domain.get_meta('source_references')[a['read_reference']['source_ref']]
    before = domain._snapshot(reference['identity'])
    backend(domain, providers, 'knowledge', [reply('submit_expert_result', {
        'asset_id':'SIM_CHILLER_01', 'summary':'Grounded source report', 'evidence_ids':[a['evidence_id']]})])
    graph=SystemAgents(domain)
    try:
        assert graph.expert('knowledge','Read source',source_refs=[a['read_reference']['source_ref']])['expert_result_accepted']
    finally: graph.close()
    new = record_evidence(domain.rt.store, 'task', before['source_tool'], before['source_id'], 'changed-version',
                          {**before['content'], 'original_text':'Actually changed original'})
    domain.source_reference(new['id'], origin='engineering_version_change')
    with pytest.raises(ToolContractError) as stale:
        domain.read_source(a['read_reference'])
    assert stale.value.code == 'STALE_SOURCE_REFERENCE'
    assert domain.read_source(stale.value.details['read_reference']) == new
    assert domain._snapshot(reference['identity']) == before
    assert domain.meta.execute('SELECT COUNT(*) FROM source_snapshots').fetchone()[0] >= 2
    assert domain.rt.store.connection.execute('SELECT COUNT(*) FROM source_evidence_versions').fetchone()[0] >= 2
    assert next(n for n in domain.rt.state()['plan_nodes'] if n['id']=='expert:knowledge')['status']=='stale'


def test_tampered_snapshot_is_rejected(session):
    domain, _, _ = session
    domain.snapshot()
    ref = next(iter(domain.get_meta('source_references').values()))
    with domain.meta:
        domain.meta.execute('UPDATE source_snapshots SET record_json=? WHERE identity=?', ('{}', digest(ref['identity'])))
    with pytest.raises(Conflict):
        domain._snapshot(ref['identity'])


def test_current_index_tampering_cannot_reuse_a_valid_snapshot_hash(session):
    domain,_,_=session
    domain.begin_expert('knowledge')
    item=domain.expert_tool('knowledge','search_fault_docs',{'query':QUERY})['evidence'][0]
    state=domain.rt.state()
    state['evidence'][item['evidence_id']]['content']['original_text']='Tampered cached original'
    domain.rt.store.update_task('task',state['state_version'],event_id='engineering_cache_tamper',evidence=state['evidence'])
    with pytest.raises(Conflict):domain.read_source(item['read_reference'])
    with pytest.raises(Conflict):domain.source_reference(item['evidence_id'],origin='engineering_tamper')


def test_invalid_source_corrects_to_goal_only_within_two_model_calls(session):
    domain, _, providers = session
    def correct(messages):
        feedback = json.loads(messages[-1]['content'])
        assert feedback['error_code'] == 'INVALID_SOURCE_REFERENCE'
        assert feedback['details']['argument'] == 'source_refs.0'
        assert feedback['details']['read_references'][0]['read_reference']['source_ref'].startswith('src_')
        return reply('delegate_monitoring', {'goal':'Read current state'})
    model = backend(domain, providers, 'coordinator', [reply('delegate_monitoring', {'goal':'Read', 'source_refs':['SIM_CHILLER_01']}), correct])
    graph = SystemAgents(domain)
    try:
        result = graph._coordinate({})
        assert result['decision'] == {'action':'delegate_monitoring','arguments':{'goal':'Read current state'}}
        assert model.calls == 2 and domain.rt.state()['budget']['coordinator_steps'] == 2
        assert not domain.rt.state()['operations']
        assert 'source_refs/report_refs不是必填项' in COORDINATOR_PROMPT
    finally: graph.close()


def test_unknown_low_level_tool_can_correct_without_graph_recursion_loss(session):
    domain, _, providers = session
    def correct(messages):
        failure = json.loads(messages[-1]['content'])
        assert failure['error_code'] == 'UNKNOWN_COORDINATOR_TOOL'
        assert 'delegate_plan' in failure['details']['available_tools']
        return reply('delegate_plan', {'goal':'Prepare inspection draft'})
    model = backend(domain, providers, 'coordinator', [reply('sim_stop', {}), correct])
    graph = SystemAgents(domain)
    try:
        result = graph._coordinate({})
        assert result['decision']['action'] == 'delegate_plan' and model.calls == 2
        assert not domain.rt.state()['operations']
    finally: graph.close()


def test_only_one_coordinator_tool_can_be_selected(session):
    domain, _, providers = session
    response = reply('delegate_monitoring', {'goal':'Read'})
    response['tool_calls'] += reply('finish', {})['tool_calls']
    model = backend(domain, providers, 'coordinator', [response, reply('report_blocked', {'reason':'Bounded test'})])
    graph = SystemAgents(domain)
    try:
        assert graph._coordinate({})['decision']['action'] == 'report_blocked'
        assert model.calls == 2 and not domain.rt.state()['operations']
    finally: graph.close()


def test_two_bad_decisions_do_not_reset_or_exceed_call_allowance(session):
    domain, _, providers = session
    model = backend(domain, providers, 'coordinator', [reply('sim_stop', {}) for _ in range(3)])
    graph = SystemAgents(domain)
    try:
        value = graph._coordinate({})
        assert value['decision']['action'] == 'invalid'
        assert value['feedback']['error_code'] == 'COORDINATOR_CORRECTION_EXHAUSTED'
        assert model.calls == 2 and len(model.queue) == 1
        assert domain.rt.state()['budget']['coordinator_steps'] == 2
    finally: graph.close()


def test_global_budget_still_applies_during_correction(session):
    domain, _, providers = session
    domain.rt.meter.config['limits']['coordinator_steps'] = 1
    model = backend(domain, providers, 'coordinator', [reply('sim_stop', {}), reply('delegate_plan', {'goal':'Read'})])
    graph = SystemAgents(domain)
    try:
        with pytest.raises(BudgetExhausted): graph._coordinate({})
        assert model.calls == 1
    finally: graph.close()


def test_report_narrative_is_advice_not_an_approvable_draft(session):
    domain, _, providers = session
    backend(domain, providers, 'monitoring', [reply('submit_expert_result', {'asset_id':'SIM_CHILLER_01',
        'summary':'Proposed narrative only', 'evidence_ids':[], 'proposal':{'kind':'fixed_control_plan','flow':['create','stop','inspect']}})])
    graph = SystemAgents(domain)
    try:
        report = graph.expert('monitoring','Observe')
        assert report['handoff']['kind'] == 'advice_only' and report['handoff']['proposal_ref'] is None
        assert domain.snapshot()['ready_proposals'] == []
        assert 'request_approval' not in {t.name for t in graph._coordinator_tools()}
        with pytest.raises(ToolContractError) as error: domain.request_approval('WAPPR_001')
        assert error.value.code == 'NO_READY_PROPOSAL'
        assert not domain.rt.state()['operations']
    finally: graph.close()


def test_ready_and_executed_drafts_are_separate_and_replay_has_real_workorder(session):
    domain, _, providers = session
    domain.begin_expert('workorder')
    draft = domain.expert_tool('workorder','propose_workorder',{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'Engineering record'}})
    submit(domain)
    identity = draft['proposal_ref']['proposal_id']
    assert domain.proposal_handoff()['kind'] == 'draft_prepared'
    domain.request_approval(identity);pending=domain.rt.state()['pending_question'];domain.grant(pending);domain.execute(pending)
    snap=domain.coordinator_view()
    assert 'proposals' not in snap and snap['ready_proposals'] == []
    assert snap['executed_proposal_history'][0]['proposal_ref'] == draft['proposal_ref']
    repeated=domain.request_approval(identity)
    assert repeated['status']=='already_executed' and not repeated['new_effect']
    assert len(repeated['current_workorders'])==1 and repeated['current_workorders'][0]['status']=='WAPPR'
    assert repeated['receipts'][0]['receipt']['execution_status']=='applied'
    target=snap['current_workorders'][0]['_id']
    domain.begin_expert('workorder')
    new=domain.expert_tool('workorder','propose_workorder',{'action':'approve_workorder','target_id':target,'arguments':{}})
    submit(domain)
    graph=SystemAgents(domain)
    try:
        schema=next(t.args_schema for t in graph._coordinator_tools() if t.name=='request_approval')
        Draft202012Validator(schema).validate({'proposal_id':new['proposal_ref']['proposal_id']})
        with pytest.raises(ValidationError): Draft202012Validator(schema).validate({'proposal_id':identity})
        history=domain.request_approval(identity)
        assert history['status']=='already_executed' and history['receipts'][0]['target_id']==target
        def correction(messages):
            error=json.loads(messages[-1]['content'])
            assert error['error_code']=='PROPOSAL_ALREADY_EXECUTED'
            assert error['details']['new_effect'] is False
            assert error['details']['current_workorders'][0]['_id']==target
            assert error['details']['executed_result']['receipts'][0]['receipt']['execution_status']=='applied'
            return reply('request_approval',{'proposal_id':new['proposal_ref']['proposal_id']})
        model=backend(domain,providers,'coordinator',[reply('request_approval',{'proposal_id':identity}),correction])
        assert graph._coordinate({})['decision']['arguments']['proposal_id']==new['proposal_ref']['proposal_id']
        assert model.calls==2 and len(domain.rt.state()['operations'])==1
    finally: graph.close()


def test_old_control_draft_cannot_select_a_new_draft(session):
    domain, _, providers = session
    draft_inspection(domain)
    submit(domain)
    first = domain.proposal_handoff()['proposal_ref']
    pending = domain.request_approval(first['proposal_id'])['pending']
    domain.grant(pending)
    domain.execute(pending)

    domain.begin_expert('workorder')
    second = domain.expert_tool('workorder', 'propose_control_plan', {
        'steps': [{'action': 'sim_start', 'arguments': {}}]})['proposal_ref']
    submit(domain)
    assert first['proposal_id'] != second['proposal_id']
    assert domain.request_approval(first['proposal_id'])['status'] == 'already_executed'

    def correct(messages):
        failure = json.loads(messages[-1]['content'])
        assert failure['error_code'] == 'PROPOSAL_ALREADY_EXECUTED'
        assert failure['details']['executed_result']['proposal_ref'] == first
        assert len(failure['details']['executed_result']['receipts']) == 2
        assert failure['details']['ready_proposal_refs'] == [second]
        return reply('request_approval', {'proposal_id': second['proposal_id']})

    backend(domain, providers, 'coordinator', [reply('request_approval', {'proposal_id': first['proposal_id']}), correct])
    graph = SystemAgents(domain)
    try:
        decision = graph._coordinate({})['decision']
        assert decision['arguments']['proposal_id'] == second['proposal_id']
        result = graph._perform_action({'decision': decision})
        assert result['pending']['proposal_hash'] == second['proposal_hash']
        assert len(domain.rt.state()['operations']) == 2
    finally:
        graph.close()


def test_wait_rejects_large_ranges_and_useless_stopped_waits_without_ticks(session):
    domain, _, _ = session
    draft_inspection(domain);submit(domain);domain.request_approval('control_plan')
    pending=domain.rt.state()['pending_question'];domain.grant(pending);domain.execute(pending)
    before=domain.rt.sim.public_state('SIM_CHILLER_01')
    with pytest.raises(ToolContractError) as error: domain.wait_short(ticks=100)
    assert error.value.code=='INVALID_WAIT_RANGE'
    with pytest.raises(ToolContractError) as error: domain.wait_short(ticks=1)
    assert error.value.code=='WAIT_CANNOT_SATISFY_CURRENT_CONDITIONS'
    assert domain.rt.sim.public_state('SIM_CHILLER_01')==before
    result=domain.collect_recovery_window(max_ticks=3)
    assert result['ticks_advanced']==0 and not result['certificate_id']


def test_legitimate_delayed_stop_can_wait_and_verify_same_operation(session):
    domain, _, _ = session
    domain.rt.sim.scenario['delay_ticks']=2
    domain.begin_expert('workorder')
    domain.expert_tool('workorder','propose_control_plan',{'steps':[{'action':'sim_stop','arguments':{}}]})
    submit(domain);domain.request_approval('control_plan');pending=domain.rt.state()['pending_question'];domain.grant(pending);domain.execute(pending)
    op=next(iter(domain.rt.state()['operations']))
    assert domain.wait_context()['purpose']=='pending_operation'
    result = domain.wait_short(ticks=3)
    assert result['ticks_advanced'] == 2 and result['simulation_time'] == 2
    # Cached submitted does not justify another wait once the scheduler applied the effect.
    assert not domain.wait_context()['can_wait']
    assert op in domain.wait_context()['cached_operations_requiring_verification']
    result=domain.control('verify_operation',operation_id=op)
    assert result['status']=='succeeded'
    assert domain.rt.sim.public_state('SIM_CHILLER_01')['operating_mode']=='STOPPED'


def test_goal_only_expert_can_find_original_outside_initial_catalog(session):
    domain, _, providers = session
    target = record_evidence(domain.rt.store, 'task', 'fixture', 'older_source', '1', {'text': 'Older source'})
    for index in range(16):
        record_evidence(domain.rt.store, 'task', 'fixture', f'fixture_source_{index}', '1', {'text': 'Recent source'})

    def list_sources(messages):
        current = json.loads(messages[-1]['content'])['current']
        assert target['id'] not in [item['evidence_id'] for item in current['evidence_registry']]
        return reply('read_evidence_catalog', {'cursor': current['evidence_archive']['next_cursor']})

    def read_source(messages):
        entries = json.loads(messages[-1]['content'])['data']['entries']
        reference = next(item['read_reference'] for item in entries if item['evidence_id'] == target['id'])
        assert not domain.reviewed
        return reply('read_evidence', reference)

    report = reply('submit_expert_result', {'asset_id': target['asset_id'], 'summary': 'Read the older source.',
                                           'evidence_ids': [target['id']]})
    backend(domain, providers, 'monitoring', [list_sources, read_source, report])
    graph = SystemAgents(domain)
    try:
        assert graph.expert('monitoring', 'Locate and read the older source')['expert_result_accepted']
        assert (target['id'], target['content_hash'], target['source_version']) in domain.reviewed
    finally:
        graph.close()


def test_evidence_id_feedback_provides_actual_reference_without_repairing_arguments(session):
    domain, _, providers=session
    item=domain.snapshot()['evidence_registry'][0]
    def correct(messages):
        failure=json.loads(messages[-1]['content'])
        assert failure['details']['received']==item['evidence_id']
        ref=failure['details']['read_reference']['source_ref']
        return reply('delegate_monitoring',{'goal':'Read transferred source','source_refs':[ref]})
    model=backend(domain,providers,'coordinator',[reply('delegate_monitoring',{'goal':'Read','source_refs':[item['evidence_id']]}),correct])
    graph=SystemAgents(domain)
    try:
        choice=graph._coordinate({})['decision']
        assert choice['arguments']['source_refs']==[item['read_reference']['source_ref']] and model.calls==2
        assert not domain.reviewed
    finally:graph.close()


def test_repeated_same_query_keeps_each_retrieval_record_immutable(session):
    domain,_,_=session
    domain.begin_expert('knowledge')
    first=domain.expert_tool('knowledge','search_fault_docs',{'query':QUERY})
    eid=first['retrieval_evidence_id']
    reference=domain.source_reference(eid,origin='engineering_query_record')
    original=domain.read_source(reference)
    second=domain.expert_tool('knowledge','search_fault_docs',{'query':QUERY})
    assert second['retrieval_evidence_id']!=eid
    assert domain.read_source(reference)==original
    assert [i['read_reference'] for i in first['evidence']]==[i['read_reference'] for i in second['evidence']]


def test_latest_observation_reference_uses_record_time_not_dictionary_order(session):
    domain,_,_=session
    domain.begin_expert('monitoring')
    first=domain.expert_tool('monitoring','sim_read_state',{})
    ref=domain.source_reference(first['evidence_id'],origin='engineering_prior_observation')
    identity=domain.get_meta('source_references')[ref['source_ref']]['identity']
    original=domain.read_source(ref)
    domain.control('wait_external',ticks=1)
    second=domain.expert_tool('monitoring','sim_read_state',{})
    new_ref=domain.source_reference(second['evidence_id'],origin='engineering_latest_observation')
    assert domain.read_source(new_ref)['content']['simulation_time']==1
    assert domain._snapshot(identity)==original
    with pytest.raises(ToolContractError) as stale:
        domain.read_source(ref)
    assert stale.value.code == 'STALE_SOURCE_REFERENCE'
    assert stale.value.details['read_reference'] == new_ref


def test_saved_teacher_two_search_failure_replays_without_false_conflict(session):
    from test_system_agents import ROOT
    domain,_,providers=session
    path=ROOT/'artifacts/industrial/system_agents_20261120/v3_execution_20261124/teacher3/case_01/system_agent_audit.jsonl'
    searches=[json.loads(s)['result'] for s in path.read_text().splitlines()
              if json.loads(s)['kind']=='domain_tool_result' and json.loads(s).get('name')=='search_fault_docs']
    class Replay:
        def search(self,asset,query):
            result=copy.deepcopy(searches.pop(0))
            for key in ['evidence_id','retrieval_evidence_id']:result.pop(key,None)
            for item in result['evidence']:
                item['content_hash']=item.pop('source_content_hash')
                for key in ['evidence_id','evidence_hash','read_reference','delivery_ref']:item.pop(key,None)
            return result
    domain.rt.rag=Replay()
    domain.begin_expert('knowledge')
    first=domain.expert_tool('knowledge','search_fault_docs',{'query':'saved first query'})['evidence'][0]
    domain.expert_tool('knowledge','search_fault_docs',{'query':'saved second query'})
    model=backend(domain,providers,'knowledge',[reply('read_evidence',first['read_reference']),
        reply('submit_expert_result',{'asset_id':'SIM_CHILLER_01','summary':'Read original after two saved queries','evidence_ids':[first['evidence_id']]})])
    graph=SystemAgents(domain)
    try:
        assert graph.expert('knowledge','Read actual first-query original')['expert_result_accepted']
        assert model.calls==2
    finally:graph.close()
