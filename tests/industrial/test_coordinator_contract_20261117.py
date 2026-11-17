import copy,json
from industrial_agent.coordinator_contract_20261117 import navigation,field_contract,messages

def view():
    return {'task_id':'task','state_version':7,'goal':'Investigate public fault','expert_results':{'knowledge':{'summary':'Candidate cause; actual inspection required.','gaps':['No inspection receipt.'],'evidence_ids':['manual'],'full_result_ref':{'result_hash':'sourcehash'}}},'evidence':{'manual':{'source_tool':'search_fault_docs','source_id':'source','source_version':'1','content':{'source_authority':'project_simulation_contract','applicability_status':'CONFIRMED','title':'Public simulation rules'}}},'proposal':None,'operations':{},'completion_certificates':{},'hypotheses':[{'status':'candidate'}],'other_nested_original_data':{'must_remain':[1,2,{'x':False}]}}

def test_public_state_is_losslessly_preserved_and_not_mutated():
    state=view();before=copy.deepcopy(state);schema={'properties':{'action':{'enum':['delegate_knowledge','delegate_workorder','request_approval','finish']}}}
    for variant in ['contract_only','contract_navigation']:
        result=messages(state,schema,variant);assert json.loads(result[-1]['content'])['current_state']==before
    assert state==before

def test_navigation_copies_current_applicability_and_gaps_without_inferring_next_action():
    state=view();result=navigation(state)
    assert result['retrieved_document_applicability'][0]['applicability_status']=='CONFIRMED'
    assert result['saved_expert_results']['knowledge']['gaps']==['No inspection receipt.']
    assert not {'next_action','suggested_action','required_remedy','diagnosis'}&result.keys()
    result['saved_expert_results']['knowledge']['gaps'].append('changed')
    assert state['expert_results']['knowledge']['gaps']==['No inspection receipt.']

def test_field_table_keeps_every_original_action_and_does_not_rank_or_mask():
    actions=['handoff','delegate_workorder','finish','request_approval','ask_user','unrecognized_future_action']
    contract=field_contract({'properties':{'action':{'enum':actions}}})
    assert list(contract)==actions
    assert contract['delegate_workorder']['action_fields']==['workorder_intent','proposal_id only for execution']
    assert contract['request_approval']['action_fields']==['proposal_id']
