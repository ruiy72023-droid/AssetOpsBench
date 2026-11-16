"""Source fidelity and retrieval gates; model inference checked separately."""
import copy
import hashlib
import json
from pathlib import Path
import re

import pytest
from industrial_agent.rag.retrieval import Retriever,condition_check
from industrial_agent.rag.settings import profile

ROOT=Path(__file__).resolve().parents[2]
ASSET={'brand':'Daikin','model':'EWWD-VZXS','controller':'MicroTech','revision':'08','cooling_type':'water_cooled'}


def test_default_profile_preserves_all_tables_and_exact_source_literals():
    r=Retriever();active,source=profile()
    assert str(r.path)==active['corpus'] and r.corpus_hash==active['corpus_sha256']
    old={c['id']:c for c in [json.loads(l) for l in open('/opt/industrial-rag/corpus.jsonl')]}
    assert len(r.chunks)==32
    for c in r.chunks:
        assert c['tables']==old[c['id']]['tables']
        assert not re.search(r'(?m)^6\.\d+\s*$',c['original_text'])
        assert hashlib.sha256(c['original_text'].encode()).hexdigest()==c['content_hash']
        assert c['source_authority']=='official_product_manual' and c['source_quality_flags']==[]
        assert 'source_reading_notes' in c
    chunks={c['section']:c for c in r.chunks}
    pump=chunks['6.1.5']
    assert 'CondPump2Fault' in pump['original_text'] and 'Pump #1 may not be operating.' in pump['original_text']
    assert '1号泵' in pump['summary_zh'] and 'Pump #1' in ' '.join(pump['source_reading_notes'])
    assert chunks['6.1.6']['literal_parameters']['Baud Rate']=='19200 kBs'
    assert chunks['6.3.1']['title_zh']=='冷凝水冻结报警'
    assert '蒸发器' in chunks['6.3.1']['summary_zh'] and '乙二醇' not in chunks['6.3.1']['summary_zh']
    assert '6.4\nCircuit Events' not in chunks['6.3.8']['original_text']


@pytest.mark.parametrize('query',['zzzxxyyqq999','航空发动机涡轮叶片裂纹','aircraft turbine blade fatigue'])
def test_bm25_abstains_on_no_relevant_evidence(query):
    result=Retriever().search(ASSET,query,mode='bm25')
    assert result['status']=='INSUFFICIENT_EVIDENCE' and result['evidence']==[]
    assert result['document_status']=='MATCHED' and result['answer_status']=='NOT_VERIFIED'


def test_option_enabled_disabled_unknown_and_cache_isolation():
    r=Retriever();q='Energy Meter Communication Fail'
    enabled={**ASSET,'options':{'energy_meter':True}}
    known=r.search(enabled,q,mode='bm25')
    assert known['evidence'][0]['section']=='6.1.6'
    unknown=r.search(ASSET,q,mode='bm25')
    assert unknown['status']=='APPLICABILITY_UNCONFIRMED'
    assert any(x['field']=='options.energy_meter' for x in unknown['missing_conditions'])
    assert all(c['section']!='6.1.6' for c in unknown['evidence'])
    disabled=r.search({**ASSET,'options':{'energy_meter':False}},q,mode='bm25')
    assert all(c['section']!='6.1.6' for c in disabled['evidence'])
    assert any(e['id']=='daikin08_6.1.6' for e in disabled['condition_exclusions'])
    known['evidence'][0]['source_reading_notes'].append('do not leak this mutation')
    again=r.search(enabled,q,mode='bm25')
    assert again['cache_hit'] and 'do not leak this mutation' not in again['evidence'][0]['source_reading_notes']


def test_event_alarm_modes_are_not_interchangeable():
    r=Retriever();by_section={c['section']:c for c in r.chunks}
    for configured,yes,no in [('event','6.1.9','6.3.7'),('alarm','6.3.7','6.1.9')]:
        a={**ASSET,'configuration':{'external_fault_input_mode':configured}}
        assert condition_check(a,by_section[yes])['status']=='CONFIRMED'
        assert condition_check(a,by_section[no])['status']=='NOT_APPLICABLE'
    assert condition_check(ASSET,by_section['6.3.7'])['status']=='UNCONFIRMED'
    assert condition_check({**ASSET,'options':{'energy_meter':'false'}},by_section['6.1.6'])['status']=='UNCONFIRMED'


def test_wrong_revision_filters_before_neural_dependency():
    result=Retriever().search({**ASSET,'revision':'07'},'water flow',mode='hybrid_rerank')
    assert result['status']=='NO_APPLICABLE_DOCUMENT' and not result['evidence']


def test_every_requirement_is_bound_to_literal_source():
    for c in Retriever().chunks:
        for requirement in c['applicability_requirements']:
            assert ' '.join(requirement['source_clause'].split()) in ' '.join(c['original_text'].split())


def test_reranker_gate_is_required_even_with_high_dense_or_keyword_overlap():
    class Scorer:
        version={'backend':'scripted_unit_test_only'}
        def similarity(self,q,chunks,corpus_hash):return {c['id']:0.9 for c in chunks}
        def rerank(self,q,chunks):return {c['id']:0.4 for c in chunks}
    r=Retriever(neural=Scorer())
    no=r.search(ASSET,'condenser pump')
    assert no['status']=='INSUFFICIENT_EVIDENCE' and no['evidence']==[]
    no['relevance_policy']['min_reranker_score']=0
    assert r.policy['min_reranker_score']==0.5
    r.policy['min_reranker_score']=0.1
    changed=r.search(ASSET,'condenser pump')
    assert not changed['cache_hit'] and changed['evidence']


def test_legacy_override_cannot_bypass_current_metadata_and_conditions():
    with pytest.raises(ValueError,match='legacy or incomplete corpus metadata'):
        Retriever('/opt/industrial-rag/corpus_annotated_20261103.jsonl')
