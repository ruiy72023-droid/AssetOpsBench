import copy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/industrial'))
from audit_teacher_data import hidden_paths, projection_matches, trace_samples
from audit_teacher_semantics import pack
from industrial_agent.training import acceptance


def test_hidden_labels_are_detected_inside_nested_message_json():
    messages=[{'role':'user','content':json.dumps({'evidence':{'content':json.dumps({'private_scenario':{'responds_to_cleaning':True}})}})}]
    assert len(hidden_paths(messages))==2
    assert not hidden_paths({'content':{'observed_flow':20,'synthetic':True}})


def test_navigation_projection_cannot_change_or_invent_observations():
    original={'observations':[{'flow':i} for i in range(10)],'asset_id':'SIM_CHILLER_01'}
    compact={'observations':original['observations'][-3:],'asset_id':'SIM_CHILLER_01','full_observation_count':10,
             'view_policy':'last_three_samples_navigation_full_raw_saved_by_reference',
             'full_content_tool':{'name':'read_evidence','evidence_id':'e_actual'}}
    assert projection_matches(compact,original)
    corrupted=copy.deepcopy(compact);corrupted['observations'][0]['flow']=999
    assert not projection_matches(corrupted,original)
    assert not projection_matches({**compact,'full_observation_count':9},original)


def test_semantic_pool_retains_complete_states_and_exact_action_labels():
    rows=[]
    for i in range(2):
        state={'state_version':i,'permissions':['sim_stop'],'evidence':{'e_a':{'content':'完整原文'*1000}},'expert_results':{}}
        action={'action':'delegate_monitoring','task_id':'task','state_version':i}
        rows.append((i,{'messages':[{'role':'system','content':'rule'},{'role':'user','content':json.dumps(state)}],'completion':json.dumps(action)}))
    payload=pack(rows)
    for (i,row),decision in zip(rows,payload['decisions']):
        restored={}
        for key,ref in decision['state_field_refs'].items():
            restored[key]={k:payload['pool'][v] for k,v in ref.items()} if key in {'evidence','expert_results'} else payload['pool'][ref]
        assert restored==json.loads(row['messages'][-1]['content'])
        assert decision['action']==json.loads(row['completion'])


def test_missing_or_changed_empirical_gate_cannot_start_formal_training(tmp_path,monkeypatch):
    config=tmp_path/'configs/industrial/dual_pipeline_comparison.json';config.parent.mkdir(parents=True)
    config.write_text(json.dumps({'formal_training_acceptance':'acceptance.json','shared_training_sha256':'data'}))
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    with pytest.raises(ValueError,match='missing empirical'):acceptance.require_pretraining_acceptance('custom','data',49152)
    report={'status':'accepted','data_sha256':'wrong'};(tmp_path/'acceptance.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match='identity mismatch'):acceptance.require_pretraining_acceptance('verl','data',49152)
