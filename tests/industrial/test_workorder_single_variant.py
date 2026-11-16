import copy
from types import SimpleNamespace
import jsonschema
import pytest
from industrial_agent.runtime import Runtime, TOOLS


def scoped(permissions, role='workorder', **updates):
    state={'permissions':permissions,'proposal':None,'approval':None,'approved_plan':None,'plan_approval':None,'operations':{},**updates}
    r=object.__new__(Runtime);r.state=lambda:state;r.methods=SimpleNamespace(explicit_unknown=True)
    return r.expert_tools(role)


def get(tools,name):return next((x for x in tools if x['function']['name']==name),None)


def test_single_branch_is_exact_original_variant_and_strict():
    original=copy.deepcopy(TOOLS)
    schema=get(scoped(['create_workorder']),'propose_workorder')['function']['parameters']
    expected=next(x for x in get(TOOLS['workorder'],'propose_workorder')['function']['parameters']['oneOf'] if x['properties']['action']['const']=='create_workorder')
    assert schema==expected
    jsonschema.validate({'action':'create_workorder','arguments':{'site_id':'MAIN','description':'检查'}},schema)
    for invalid in [{},{'action':'create_workorder','arguments':{}},{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'x'},'extra':1},{'action':'close_workorder','arguments':{}},{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'x'},'target_id':'bogus'}]:
        with pytest.raises(jsonschema.ValidationError):jsonschema.validate(invalid,schema)
    assert TOOLS==original


def test_zero_multiple_permissions_and_approval_gate():
    assert get(scoped([]),'propose_workorder') is None
    assert get(scoped(['create_workorder']),'execute_workorder') is None
    multi=get(scoped(['create_workorder','close_workorder']),'propose_workorder')['function']['parameters']
    assert [x['properties']['action']['const'] for x in multi['oneOf']]==['create_workorder','close_workorder']
    assert get(scoped(['create_workorder'],proposal={'payload':{'action':'create_workorder'}},approval={'revoked':False}),'execute_workorder') is not None


def test_monitoring_and_knowledge_unchanged():
    for role in ('monitoring','knowledge'):
        assert scoped([],role)==TOOLS[role]


def test_multiple_branches_expose_fields_without_widening_payload_contract():
    schema=get(scoped(['create_workorder','close_workorder']),'propose_workorder')['function']['parameters']
    assert schema['type']=='object'
    assert set(schema['required'])=={'action','arguments'}
    assert set(schema['properties'])=={'action','arguments','target_id'}
    assert schema['properties']['action']['enum']==['create_workorder','close_workorder']
    old={'oneOf':copy.deepcopy(schema['oneOf'])}
    payloads=[{},None,[],{'action':'create_workorder','arguments':{'site_id':'MAIN','description':'检查'}},
              {'action':'close_workorder','arguments':{'certificate_id':'completion_123'},'target_id':'wo1'},
              {'action':'close_workorder','arguments':{}},
              {'action':'create_workorder','arguments':{'site_id':'MAIN','description':'检查'},'target_id':'asset'},
              {'action':'start_workorder','arguments':{},'target_id':'wo1'},
              {'action':'close_workorder','arguments':{'certificate_id':'completion_123'},'extra':True}]
    for payload in payloads:
        assert jsonschema.Draft202012Validator(schema).is_valid(payload)==jsonschema.Draft202012Validator(old).is_valid(payload)
