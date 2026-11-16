import copy,json,pytest
from industrial_agent.compact_knowledge_gate_20261110 import validate
TRACE=[{'kind':'tool_result','role':'knowledge','name':'read_evidence','result':{'id':'e_read'}}]
BASE={'asset_id':'SIM_CHILLER_01','summary':'资料列出待核查原因，根因未确认。','evidence_ids':['e_read'],'gaps':['尚无实地检查。']}

def test_valid_real_read_id():
 assert validate(json.dumps(BASE,ensure_ascii=False),TRACE)['evidence_ids']==['e_read']

@pytest.mark.parametrize('change',[{'evidence_ids':['e_fake']},{'evidence_ids':[]},{'gaps':[]},{'summary':'根因已确认。'},{'summary':'只读资料。','gaps':['资料不足。']},{'execution':{'status':'executed'}},{'proposal':{'x':1}}])
def test_invalid_result_is_rejected(change):
 obj={**BASE,**change}
 with pytest.raises(ValueError):validate(obj,TRACE)

def test_incomplete_json_rejected():
 with pytest.raises(ValueError):validate('{"asset_id":',TRACE)

def test_missing_required_fields_rejected():
 with pytest.raises(ValueError):validate('{}',TRACE)

def test_search_result_without_read_is_rejected():
 with pytest.raises(ValueError):validate(BASE,[{'kind':'tool_result','role':'knowledge','name':'search_fault_docs','result':{'id':'e_read'}}])


def test_direct_catalog_evidence_id_and_unexecuted_draft_allowed():
 obj={**BASE,'evidence_ids':['e_read','e_catalog'],'proposal':{'kind':'draft'}}
 trace=TRACE+[{'kind':'tool_result','role':'knowledge','name':'get_failure_modes','result':{'evidence_id':'e_catalog','status':'NO_CATALOG_ENTRY'}}]
 assert validate(obj,trace)['proposal']['kind']=='draft'

def test_search_id_does_not_make_an_unread_manual_valid():
 trace=TRACE+[{'kind':'tool_result','role':'knowledge','name':'search_fault_docs','result':{'evidence_id':'e_search','evidence':[{'evidence_id':'e_unread'}]}}]
 with pytest.raises(ValueError):validate({**BASE,'evidence_ids':['e_unread']},trace)


def test_authorized_kind_textual_draft_accepted_and_conflict_rejected():
 obj={**BASE,'proposal':{'authorized_kind':'draft','type':'textual_draft'}}
 assert validate(obj,TRACE)['proposal']['authorized_kind']=='draft'
 with pytest.raises(ValueError):validate({**BASE,'proposal':{'kind':'approved','authorized_kind':'draft'}},TRACE)
