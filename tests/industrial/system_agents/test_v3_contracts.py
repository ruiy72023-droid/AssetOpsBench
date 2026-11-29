"""Regress actual failed handoffs using real domain services and scripted models."""
import copy
import json
import pytest

from industrial_agent.state.store import Conflict, digest
from industrial_agent.state.protocol import record_evidence
from industrial_agent.system_agents.contracts import ToolContractError, segment, original_json
from industrial_agent.system_agents.graph import SystemAgents
from industrial_agent.system_agents.context import fit_explicit_records
from test_system_agents import session, reply, FunctionalBackend, scripted_final, QUERY, draft_inspection, submit


def backend(domain, providers, role, queue):
    model = FunctionalBackend(providers[role].trace)
    providers[role] = domain.rt.providers[role] = model
    model.queue = queue
    return model


def test_rejected_report_corrects_inside_same_delegation_and_acceptance_ends(session):
    domain, _, providers = session
    domain.begin_expert('knowledge')
    found = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY})
    item = found['evidence'][0]
    assert not domain.reviewed  # tool preparation did not deliver a model input
    attempts = []
    def correction(messages):
        rejection = json.loads(messages[-1]['content'])
        assert rejection['success'] is False and rejection['error_code'] == 'SOURCE_NOT_DELIVERED'
        attempts.append(domain.get_meta('active_delegation'))
        return reply('read_evidence', rejection['details']['read_references'][0])
    final = {'asset_id': 'SIM_CHILLER_01', 'summary': 'Cites the actually delivered original.', 'evidence_ids': [item['evidence_id']]}
    model = backend(domain, providers, 'knowledge', [reply('submit_expert_result', final), correction,
                                                   reply('submit_expert_result', final)])
    graph = SystemAgents(domain)
    try:
        assert graph.expert('knowledge', 'Read and cite an original')['expert_result_accepted']
        assert attempts == [domain.get_meta('active_delegation')]
        assert model.calls == 3 and model.queue == []
        assert domain.rt.state()['budget']['unknown_usage_calls'] == 0
    finally:
        graph.close()


def test_delivery_is_request_and_recipient_specific(session):
    domain, _, providers = session
    domain.begin_expert('knowledge')
    found = domain.expert_tool('knowledge', 'search_fault_docs', {'query': QUERY})
    item = found['evidence'][0]
    raw = domain.read_record('evidence', item['evidence_id'])
    delivered = domain.source_value(raw)
    domain.record_model_delivery('coordinator', 'coordinator_request', [{'role': 'user', 'content': json.dumps(delivered)}])
    assert not domain.reviewed
    model = backend(domain, providers, 'knowledge', [reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01',
        'summary': 'Received a transferred original.', 'evidence_ids': [item['evidence_id']]})])
    graph = SystemAgents(domain)
    try:
        assert graph.expert('knowledge', 'Use the explicitly transferred original', source_refs=[item['read_reference']['source_ref']])['expert_result_accepted']
        assert model.calls == 1
        rows = [json.loads(line) for line in domain.audit_path.read_text().splitlines()]
        requests = {r['id'] for r in rows if r['kind'] == 'model_request'}
        receipts = [r for r in rows if r['kind'] == 'model_content_delivered' and r['recipient_role'] == 'knowledge']
        assert any(r['delivery_kind'] == 'original' and r['model_request_id'] in requests for r in receipts)
        assert any(r['delivery_kind'] == 'catalog' for r in receipts)
        domain.begin_expert('workorder')
        assert not domain.reviewed
    finally:
        graph.close()


def test_business_draft_handoff_reuses_report_without_claiming_original_reads(session):
    domain, _, providers = session
    backend(domain, providers, 'knowledge', [reply('search_fault_docs', {'query': QUERY}), scripted_final(domain, 'knowledge')])
    graph = SystemAgents(domain)
    try:
        graph.expert('knowledge', 'Retrieve actual knowledge')
        report_ref = domain.get_meta('latest_report_refs')['knowledge']
        def inspect_draft(messages):
            result = json.loads(messages[-1]['content'])
            assert result['success'] and result['data']['next_actor'] == 'coordinator'
            assert result['data']['business_effect_applied'] is False
            assert not domain.read_record('history')['entries'][-1].get('receipt')
            return reply('submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'One creation draft prepared; prior diagnosis is background.',
                'historical_report_refs': [report_ref], 'evidence_ids': []})
        model = backend(domain, providers, 'workorder', [reply('propose_workorder', {'action': 'create_workorder',
            'arguments': {'description': 'Maintenance record', 'site_id': 'MAIN'}}), inspect_draft])
        value = graph.expert('workorder', 'Prepare one business transition', report_refs=[report_ref])
        assert value['expert_result_accepted'] and model.calls == 2
        assert not domain.reviewed and report_ref in domain.delivered_reports
        assert domain.snapshot()['current_workorders'] == []
        assert domain.snapshot()['approval_options'][0]['status'] == 'ready_for_approval'
        assert not domain.rt.state()['operations']
        # Historical delivery does not license new source-based assertions.
        source = next(eid for eid,e in domain.rt.state()['evidence'].items() if e['source_tool']=='search_fault_docs')
        with pytest.raises(ToolContractError, match='not read'):
            domain.expert_tool('workorder','submit_expert_result', {'asset_id': 'SIM_CHILLER_01', 'summary': 'New diagnosis',
                'historical_report_refs': [report_ref], 'hypotheses': [{'id':'new', 'claim':'New candidate assertion',
                'status':'candidate','support_ids':[source]}]})
    finally:
        graph.close()


def test_unreceived_report_cannot_be_cited(session):
    domain, _, _ = session
    domain.begin_expert('knowledge')
    ref = domain.save_accepted_report('knowledge', {'asset_id':'SIM_CHILLER_01','summary':'Prior report','evidence_ids':[]})
    domain.begin_expert('workorder')
    with pytest.raises(ToolContractError, match='receive'):
        domain.expert_tool('workorder','submit_expert_result', {'asset_id':'SIM_CHILLER_01','summary':'Business facts', 'historical_report_refs':[ref]})


def test_source_capability_retains_change_detection_across_delegations(session):
    domain, _, _ = session
    domain.begin_expert('knowledge')
    item = domain.expert_tool('knowledge','search_fault_docs',{'query':QUERY})['evidence'][0]
    old = domain.rt.state()['evidence'][item['evidence_id']]
    domain.begin_expert('workorder')
    record_evidence(domain.rt.store,'task',old['source_tool'],old['source_id'],'new_version',{**old['content'],'original_text':'Changed source'})
    with pytest.raises(ToolContractError) as stale:
        domain.expert_tool('workorder','read_evidence',item['read_reference'])
    assert stale.value.code == 'STALE_SOURCE_REFERENCE'
    assert domain.read_source(stale.value.details['read_reference'])['source_version'] == 'new_version'


def test_unknown_inspection_cannot_preauthorize_remedy(session):
    domain, _, _ = session
    domain.begin_expert('workorder')
    with pytest.raises(ToolContractError) as error:
        domain.expert_tool('workorder','propose_control_plan',{'steps':[
            {'action':'sim_stop','arguments':{}}, {'action':'sim_inspect','arguments':{'inspection':'condenser'}},
            {'action':'sim_maintenance','arguments':{'procedure':'clean_condenser'}}]})
    assert error.value.code == 'INSPECTION_RESULT_REQUIRED'
    assert not domain.rt.state()['approved_plan'] and not domain.rt.state()['operations']


def test_parameter_only_inspection_cannot_authorize_cleaning(session):
    domain, _, _ = session
    # Explicit synthetic engineering fixture; no real model and no hidden label in its input.
    domain.rt.sim.scenario['inspection_finding'] = 'synthetic setpoint response'
    draft_inspection(domain); submit(domain)
    domain.request_approval('control_plan')
    pending = domain.rt.state()['pending_question']
    domain.grant(pending); domain.execute(pending)
    domain.begin_expert('workorder')
    with pytest.raises(ToolContractError) as error:
        domain.expert_tool('workorder','propose_control_plan',{'steps':[{'action':'sim_maintenance','arguments':{'procedure':'clean_condenser'}}]})
    assert error.value.code == 'CLEANING_BASIS_REQUIRED'
    assert all(json.loads(op['payload_json'])['action'] != 'sim_maintenance' for op in domain.rt.store.connection.execute('SELECT * FROM operations'))


def test_8192_feedback_bound_preserves_a_5731_byte_result(session):
    domain, _, _ = session
    domain.start_progress()
    result = {'original_text': 'x' * 5700}
    feedback = domain.action_feedback('delegate_knowledge',{},result)
    assert feedback['result'] == result and 'result_in_archive' not in feedback


def test_explicit_oversize_returns_ranges_without_sending_original(session):
    domain, _, _ = session
    source = record_evidence(domain.rt.store,'task','test_original','large','1',{'original_text':'中文abc' * 50000})
    actual = domain.source_value(source)
    messages = [{'role':'user','content':json.dumps({'current':{},'last_result':{'action':'read_record',
        'arguments':{'kind':'evidence','identity':source['id']},'result':actual}})}]
    result, _ = fit_explicit_records(domain,object(),messages,{'model':'TEST','max_tokens':4096})
    failure = json.loads(result[0]['content'])['last_result']['result']
    assert failure['success'] is False and failure['error_code']=='RECORD_EXCEEDS_REQUEST_CAPACITY'
    assert not domain.reviewed
    assert failure['details']['read']['arguments']['max_bytes'] == 8192
    assert '中文abc' not in result[0]['content']


def test_segmented_original_is_lossless_version_bound_and_requires_all_deliveries(session):
    domain, _, _ = session
    source = record_evidence(domain.rt.store,'task','search_fault_docs','engineering_large','1',{'original_text':'中文abc' * 1900})
    domain.begin_expert('knowledge')
    result = []; offset = 0
    while True:
        page = domain.read_segment('evidence', source['id'], offset, 8192, digest(source))
        assert not domain.reviewed
        domain.record_model_delivery('knowledge','scripted_delivery_'+str(offset),[{'role':'tool','content':json.dumps(page)}])
        result.append(page['text'])
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert json.loads(''.join(result)) == source
    assert (source['id'],source['content_hash'],source['source_version']) in domain.reviewed
    with pytest.raises(Conflict):
        domain.read_segment('evidence',source['id'],0,8192,'wrong_record_hash')


def test_range_offsets_respect_utf8_boundaries():
    value = {'text':'中🙂文' * 20}
    pieces = []; offset = 0
    while True:
        page = segment(value,offset=offset,max_bytes=5,expected_record_hash=digest(value))
        assert len(page['text'].encode()) <= 5
        pieces.append(page['text'])
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert ''.join(pieces) == original_json(value)


def test_rejected_submissions_do_not_reset_expert_budget(session):
    domain, _, providers = session
    model = backend(domain, providers, 'monitoring', [reply('submit_expert_result',
        {'asset_id':'SIM_CHILLER_01','summary':'x' * 1300}) for _ in range(12)])
    graph = SystemAgents(domain)
    try:
        result = graph.expert('monitoring','Return a valid report')
        assert not result['expert_result_accepted'] and model.calls == 8
        assert domain.rt.state()['budget']['expert_steps'] == 8
        assert len(model.queue) == 4
    finally:
        graph.close()


def test_explicit_read_token_capacity_includes_output_and_tools(session):
    from industrial_agent.system_agents.context import ContextBudgetExhausted
    domain, _, _ = session
    e = record_evidence(domain.rt.store,'task','test_original','token_fixture','1',{'original_text':'TOKEN_CAPACITY_FIXTURE' * 300})
    messages = [{'role':'assistant','content':None,'reasoning_content':'KEEP_REASONING',
        'tool_calls':[{'id':'read','type':'function','function':{'name':'read_evidence','arguments':'{}'}}]},
        {'role':'tool','tool_call_id':'read','content':json.dumps({'success':True,'data':domain.source_value(e)})}]
    class ActualCapacity:
        def check_context_capacity(self, body):
            assert body['max_tokens'] == 16384 and body['tools'] == [{'function':'frozen_tool_schema'}]
            if 'TOKEN_CAPACITY_FIXTURE' in str(body['messages']):
                raise ContextBudgetExhausted('actual tokens plus reserve exceed context')
    fitted, _ = fit_explicit_records(domain, ActualCapacity(), messages, {'max_tokens':16384,'tools':[{'function':'frozen_tool_schema'}]})
    assert fitted[0] == messages[0]
    assert fitted[1]['tool_call_id'] == 'read'
    assert json.loads(fitted[1]['content'])['error_code'] == 'RECORD_EXCEEDS_REQUEST_CAPACITY'
    assert not domain.reviewed
