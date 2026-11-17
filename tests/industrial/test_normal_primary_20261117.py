import copy,json
from pathlib import Path
import pytest
from industrial_agent.environment.normal_initial_parameters_20261117 import validate_initial_parameters
from industrial_agent.normal_knowledge_20261117 import NormalKnowledge,CHUNKS
from industrial_agent.normal_prompt_20261117 import compact_messages,chinese_messages,decision_facts
from industrial_agent.schemas import Action
from industrial_agent.runtime import Runtime

ROOT=Path(__file__).resolve().parents[2]
@pytest.mark.parametrize('value',[False,None,'7',4,16,float('nan')])
def test_invalid_visible_initial_parameter_rejected(value):
    with pytest.raises(ValueError):validate_initial_parameters({'version':'normal_visible_initial_parameters_v1','temperature_setpoint':value})

def test_valid_initial_setting_is_observed_parameter_not_hidden_cause():
    assert validate_initial_parameters({'version':'normal_visible_initial_parameters_v1','temperature_setpoint':8})=={'temperature_setpoint':8.}
    with pytest.raises(ValueError):validate_initial_parameters({'version':'normal_visible_initial_parameters_v1','temperature_setpoint':8,'hidden_cause':'fouling'})

def test_default_prompt_hook_does_not_change_old_protocol_messages():
    rt=object.__new__(Runtime);m=[{'role':'system','content':'original'},{'role':'user','content':'{}'}]
    assert rt.coordinator_messages(m,{}, {}) is m

@pytest.mark.parametrize('variant',['chinese','chinese_examples','chinese_facts_examples'])
def test_candidate_keeps_complete_public_state_and_never_invents_next_action(variant):
    view={'task_id':'task','state_version':1,'goal':'observe','authorized_goal_kind':'query','evidence':{'e':{'source_tool':'sim_read_state','content':{'flow':20}}},'approval_options':[],'permissions':[]}
    before=copy.deepcopy(view);m=chinese_messages(view,Action.model_json_schema(),variant);body=json.loads(m[-1]['content']);observed=body['current_state'] if variant=='chinese_facts_examples' else body
    assert observed==before and view==before
    f=decision_facts(view);assert 'action' not in f and 'next_action' not in f and f['saved_evidence_by_tool']=={'sim_read_state':['e']}


def test_project_sources_do_not_bypass_unknown_oem_applicability():
    class OEM:
        metadata={}
        def search(self,*a,**kw):return {'document_status':'APPLICABILITY_UNCONFIRMED','status':'APPLICABILITY_UNCONFIRMED','evidence':[]}
        def close(self):pass
    rag=NormalKnowledge(OEM());r=rag.search({},'LOW_CONDENSER_FLOW');assert r['status']=='APPLICABILITY_UNCONFIRMED' and not r['evidence']


def test_project_handbook_is_separate_and_does_not_expose_active_profile():
    chunks=[json.loads(s) for s in CHUNKS.read_text().splitlines()]
    assert all(c['source_authority']=='project_simulation_contract' for c in chunks)
    assert all('recovery_profile' not in c and 'target_setpoint' not in c for c in chunks)
    assert len({c['source_sha256'] for c in chunks})==1


def test_all_dev_cases_are_predeclared_normal_cases_without_public_fault_labels():
    base=ROOT/'data/industrial/normal_primary_20261117';pub=[json.loads(s) for s in (base/'public.jsonl').read_text().splitlines()];private=[json.loads(s) for s in (base/'private.jsonl').read_text().splitlines()]
    assert len([r for r in private if r['split']=='dev'])==9
    assert len({r['group'] for r in private})==3
    for p,t in zip(pub,private):
        assert p['task_id']==t['task_id'];assert not any(x in p['task_id'] for x in ['fouling','setpoint','combined'])
        assert t['scenario']['delay_ticks']==0 and t['scenario']['event'] is None and t['scenario']['query_failures']==0
        assert '"action"' not in p['goal'] and 'sim_maintenance' not in p['goal']
        assert t['normal_primary']['public_target']==float(p['goal'].split('temperature_setpoint=')[1].split('，')[0])
