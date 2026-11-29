import json

import pytest

from industrial_agent.state.store import Conflict
from industrial_agent.state.protocol import record_evidence
from industrial_agent.system_agents.contracts import ToolContractError
from industrial_agent.system_agents.graph import SystemAgents
from test_system_agents import reply, session
from test_v3_contracts import backend


def test_coordinator_can_correct_superseded_observation_after_tick(session):
    domain, _, providers = session
    previous = next(item for item in domain.snapshot()['evidence_registry']
                    if item['source_tool'] == 'runtime_context_observation')
    old_ref = previous['read_reference']['source_ref']
    domain.control('wait_external', ticks=1)
    current = next(item for item in domain.snapshot()['evidence_registry']
                   if item['source_tool'] == 'runtime_context_observation')
    new_ref = current['read_reference']['source_ref']
    assert previous['evidence_id'] == current['evidence_id']
    assert old_ref != new_ref

    def correct(messages):
        feedback = json.loads(messages[-1]['content'])
        assert feedback['error_code'] == 'STALE_SOURCE_REFERENCE'
        assert feedback['details']['received'] == old_ref
        assert feedback['details']['read_reference'] == {'source_ref': new_ref}
        return reply('delegate_monitoring', {'goal': 'Read running state', 'source_refs': [new_ref]})

    model = backend(domain, providers, 'coordinator', [
        reply('delegate_monitoring', {'goal': 'Read running state', 'source_refs': [old_ref]}), correct,
    ])
    graph = SystemAgents(domain)
    try:
        tool = next(tool for tool in graph._coordinator_tools() if tool.name == 'delegate_monitoring')
        choices = tool.args_schema['properties']['source_refs']['items']['enum']
        assert old_ref not in choices and new_ref in choices
        decision = graph._coordinate({})['decision']
        assert decision['arguments']['source_refs'] == [new_ref]
        assert model.calls == 2
        with pytest.raises(ToolContractError) as stale:
            domain.read_source({'source_ref': old_ref})
        assert stale.value.code == 'STALE_SOURCE_REFERENCE'
        assert domain.read_source({'source_ref': new_ref})['content']['simulation_time'] == 1
    finally:
        graph.close()


def test_expert_can_refresh_changed_original_and_submit_grounded_report(session):
    domain, _, providers = session
    original = record_evidence(domain.rt.store, 'task', 'search_fault_docs', 'test-manual', 'v1',
                               {'original_text': 'Original edition'})
    old_ref = domain.source_reference(original['id'], origin='test_old_edition')
    current = record_evidence(domain.rt.store, 'task', 'search_fault_docs', 'test-manual', 'v2',
                              {'original_text': 'Corrected edition'})

    def correct(messages):
        feedback = json.loads(messages[-1]['content'])
        assert feedback['error_code'] == 'STALE_SOURCE_REFERENCE'
        assert feedback['details']['previous_source_version'] == 'v1'
        assert feedback['details']['current_source_version'] == 'v2'
        return reply('read_evidence', feedback['details']['read_reference'])

    report = reply('submit_expert_result', {'asset_id': current['asset_id'], 'summary': 'Read the current manual.',
                                           'evidence_ids': [current['id']]})
    model = backend(domain, providers, 'knowledge', [reply('read_evidence', old_ref), correct, report])
    graph = SystemAgents(domain)
    try:
        assert graph.expert('knowledge', 'Read the current manual')['expert_result_accepted']
        assert model.calls == 3
        assert domain.reviewed == {(current['id'], current['content_hash'], 'v2')}
    finally:
        graph.close()


def test_superseded_reference_with_corrupt_current_record_is_integrity_stop(session):
    domain, _, _ = session
    original = record_evidence(domain.rt.store, 'task', 'search_fault_docs', 'test-manual', 'v1',
                               {'original_text': 'Original edition'})
    old_ref = domain.source_reference(original['id'], origin='test_old_edition')
    current = record_evidence(domain.rt.store, 'task', 'search_fault_docs', 'test-manual', 'v2',
                              {'original_text': 'Corrected edition'})
    state = domain.rt.state()
    state['evidence'][current['id']]['content']['original_text'] = 'Tampered edition'
    domain.rt.store.update_task('task', state['state_version'], event_id='corrupt_current_source',
                                evidence=state['evidence'])
    with pytest.raises(Conflict, match='current source index content hash mismatch'):
        domain.read_source(old_ref)
