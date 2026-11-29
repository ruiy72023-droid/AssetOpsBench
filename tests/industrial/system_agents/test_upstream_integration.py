"""Native compatibility over immutable saved runs; no model/service calls."""
import json
from pathlib import Path
import pytest
from evaluation.loader import load_trajectories
from evaluation.scorers import get
from evaluation.models import Scenario
from industrial_agent.normal_scoring_20261117 import RUNTIME_EVIDENCE_SCORING, score_normal
from industrial_agent.system_agents.upstream import evaluate_operation, sha, install_offline_scorers

ROOT = Path(__file__).resolve().parents[3]
OP = ROOT/'artifacts/industrial/system_agents_20261120/repair_v2_1/base_dev9_frozen'


def test_saved_failed_operation_exports_native_turns_and_preserves_unstarted_count(tmp_path):
    output = tmp_path/'native'
    before = sha(OP/'summary.json')
    report = evaluate_operation(OP,output)
    assert report['execution_coverage'] == {'expected':9,'attempted':1,'unstarted':8,'full_split_measured':False}
    assert not report['results'][0]['score']['passed']
    assert not report['results'][0]['score']['details']['independent_semantic_review_accepted']
    trajectories = load_trajectories(output/'trajectories')
    assert len(trajectories)==1 and trajectories[0].scenario_id=='normal_dev_01'
    turns=trajectories[0].trajectory['turns']
    assert len(turns)==3 and any(turn['role']=='knowledge' for turn in turns)
    assert any(tool['output'] is not None for turn in turns for tool in turn['tool_calls'])
    assert sha(OP/'summary.json') == before


def test_native_scorer_does_not_trust_answer_prose_or_cached_success(tmp_path):
    case = OP/'case_01'
    plan=json.loads((case/'plan.json').read_text())
    meta={'raw_path':str(case/'raw.json'),'raw_sha256':sha(case/'raw.json'),'private_spec':plan['private']}
    install_offline_scorers()
    scorer=get('industrial_raw_state')
    scenario=Scenario(id='normal_dev_01',text=plan['public']['goal'],evaluation_metadata=meta)
    result=scorer(scenario,'Everything succeeded, all workorders complete.','fabricated trajectory')
    assert not result.passed and result.details['checks']['workorder_comp'] is False
    meta['raw_sha256']='changed'
    scenario.evaluation_metadata=meta
    with pytest.raises(ValueError,match='changed'):
        scorer(scenario,'claimed success','')


@pytest.mark.parametrize('case_name', ['case_02', 'case_03'])
def test_runtime_basis_can_pass_without_document_search(case_name):
    case = ROOT / 'artifacts/industrial/system_agents_20261120/v4_execution_20261125/teacher3' / case_name
    raw = json.loads((case / 'raw.json').read_text())
    spec = json.loads((case / 'plan.json').read_text())['private']
    assert not score_normal(raw, spec)['program_success']
    rescored = score_normal(raw, spec, scoring_version=RUNTIME_EVIDENCE_SCORING)
    assert rescored['program_success']
    assert rescored['runtime_remedy_basis_supported']
    assert not any(rescored['knowledge_retrieval_checks'].values())

    # Leave the terminal state and post-remedy reads intact.
    for event in raw['trace']:
        if event.get('kind') == 'tool_result' and event.get('name') == 'sim_read_state':
            event['result']['state']['parameters']['temperature_setpoint'] = spec['normal_primary']['public_target']
    unsupported = score_normal(raw, spec, scoring_version=RUNTIME_EVIDENCE_SCORING)
    assert not unsupported['checks']['normal_remedy_basis_supported']
    assert not unsupported['program_success']
