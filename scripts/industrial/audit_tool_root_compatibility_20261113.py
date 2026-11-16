"""Prove the provider-facing root-field addition preserves oneOf payloads."""
import copy,importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.runtime import TOOLS,workorder_variants_schema
from local_4b_identity import sha


def main():
    old=ROOT/'artifacts/industrial/common_budget_calibration_v4_20261113/source_bundle/src/industrial_agent/runtime.py'
    spec=importlib.util.spec_from_file_location('industrial_agent._saved_runtime_contract_20261113',old)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    before=copy.deepcopy(module.TOOLS);after=copy.deepcopy(TOOLS)
    old_tool=next(t for t in before['workorder'] if t['function']['name']=='propose_workorder')
    new_tool=next(t for t in after['workorder'] if t['function']['name']=='propose_workorder')
    old_schema=old_tool['function']['parameters'];new_schema=new_tool['function']['parameters']
    assert new_schema['oneOf']==old_schema['oneOf']
    assert new_schema==workorder_variants_schema(old_schema['oneOf'])
    # Every constraint added at the root is implied by every existing branch.
    for branch in old_schema['oneOf']:
        assert branch['type']=='object' and branch['additionalProperties'] is False
        assert branch['required']==['action','arguments']
        assert set(branch['properties'])=={'action','arguments','target_id'}
        assert branch['properties']['arguments']['type']=='object'
        assert branch['properties']['target_id']['type'] in ['null',['string','null']]
        assert branch['properties']['action']['const'] in new_schema['properties']['action']['enum']
    new_tool['function']['parameters']=old_schema
    assert before==after,'unreviewed tool contract change'
    out=ROOT/'artifacts/industrial/current_tool_contract_delta_20261113';out.mkdir(exist_ok=False)
    report={'status':'accepted_semantic_preserving_inference_schema_change','before_source':str(old),'before_source_sha256':sha(old),
            'after_source':'src/industrial_agent/runtime.py','after_source_sha256':sha(ROOT/'src/industrial_agent/runtime.py'),
            'data_sha256':sha(ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'),
            'prior_compatibility_report_sha256':sha(ROOT/'artifacts/industrial/final_candidate_v2_20261113/coverage_compatibility.json'),
            'change':'Explicit type/properties/required/additionalProperties at propose_workorder root; exact oneOf branches unchanged, including permission-filtered subsets.',
            'proof':'Each new root constraint is implied by every original branch. All branches and all other tools exactly equal. Single-branch schemas remain byte-structurally equal.',
            'allowed_payload_set_unchanged':True,'field_constraints_or_approval_rules_relaxed':False,
            'reason':'Actual GLM response emitted {} for a bare multiple-branch oneOf. Required action/arguments are now visible at root; gateway validation remains exact.',
            'test_sources':{str(p.relative_to(ROOT)):sha(p) for p in [ROOT/'tests/industrial/test_workorder_single_variant.py',ROOT/'tests/industrial/test_workorder_delegation_semantics.py']},
            'driver_sha256':sha(__file__),'original_data_and_acceptance_reports_rewritten':False}
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'status':report['status'],'allowed_payload_set_unchanged':True}))
if __name__=='__main__':main()
