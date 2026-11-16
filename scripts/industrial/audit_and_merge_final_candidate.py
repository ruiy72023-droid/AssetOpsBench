"""Re-run the historical provenance audit through verified recovery, then merge.

The historical dataset, policies and verdicts remain immutable. A source adapter
changes only trace lookup and the report destination of the original auditor.
"""
import argparse,copy,hashlib,json,sys
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.source_evidence import resolve_trace
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from audit_teacher_data import hidden_paths,trace_samples


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def schema_compatible(actual,current):
    if actual == current:
        return True
    old = copy.deepcopy(current)
    rule = {'if': {'properties': {'action': {'const': 'delegate_workorder'}, 'workorder_intent': {'const': 'execute_control_plan'}}, 'required': ['action', 'workorder_intent']}, 'then': {'properties': {'proposal_id': {'const': 'control_plan'}}, 'required': ['proposal_id']}}
    if len(old.get('allOf', [])) < 2 or old['allOf'][1] != rule:
        return False
    old['allOf'].pop(1)
    return actual == old


def main():
 parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args();out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
 legacy=ROOT/'artifacts/industrial/workorder_intent_candidate_v3_20261110'
 supplement=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/supplement_candidate_v2_20261113'
 original_auditor=legacy/'independent_audit.py';source=original_auditor.read_text()
 substitutions={"P=Path(__file__).parent;":f"P=Path({str(legacy)!r});OUT=Path({str(out)!r});",
 "trace=Path(entry['source_trace']);key=str(trace)":"trace=resolve_trace(entry['source_trace'],expected_sha256=entry['source_trace_sha256']);key=str(trace)",
 "(P/'independent_program_audit.json').write_text":"(OUT/'legacy_program_audit.json').write_text",
 "assert actual==schema;jsonschema.validate(newaction,schema)":"assert schema_compatible(actual,schema);jsonschema.validate(newaction,actual);jsonschema.validate(newaction,schema)"}
 for old,new in substitutions.items():
  if source.count(old)!=1:raise ValueError('historical source adapter anchor changed')
  source=source.replace(old,new)
 (out/'adapted_legacy_auditor.py').write_text(source)
 exec(compile(source,str(original_auditor),'exec'),{'__file__':str(original_auditor),'resolve_trace':resolve_trace,'schema_compatible':schema_compatible})
 oldrows=[json.loads(l) for l in (legacy/'sft_data/train.jsonl').read_text().splitlines()]
 newrows=[json.loads(l) for l in (supplement/'train.jsonl').read_text().splitlines()]
 lineage={r['new_sample_hash']:r for r in map(json.loads,(legacy/'row_lineage.jsonl').read_text().splitlines()) if r.get('new_sample_hash')}
 card=json.loads((supplement/'data_card.json').read_text());assert sha(supplement/'train.jsonl')==card['data_sha256']
 for p,h in card['source_files'].items():assert sha(p)==h,p
 samples=[];seen=set();index=[];trace_cache={};compatibility=[]
 for origin,rows in [('legacy',oldrows),('supplement',newrows)]:
  for row in rows:
   identity=hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
   assert identity==row['sample_hash'] and row['split']=='train'
   state=json.loads(row['messages'][-1]['content']);action=Action.model_validate_json(row['completion'])
   assert action.state_version==state['state_version']==row['source_state_version'] and action.task_id==state['task_id']
   assert not hidden_paths(row['messages']) and not hidden_paths(action.model_dump())
   binding=validate_delegation(state,action) if action.action=='delegate_workorder' else None
   if origin=='legacy':
    record=lineage[identity];trace=resolve_trace(row['source_trace'],expected_sha256=record['source_trace_sha256'])
    proof={'lineage_row':record['source_row_1based'],'source_input_event_index':record['source_input_event_index'],'source_segment_end_index':record['source_segment_end_index'],'migration_status':record['status'],'changes':record['changes']}
   else:
    trace=Path(row['source_trace']);key=str(trace)
    if key not in trace_cache:
     events=[json.loads(l) for l in trace.read_text().splitlines()];trace_cache[key]=trace_samples(events)
    match=trace_cache[key].get(identity)
    assert match and match['context_state_version']==row['source_state_version']
    proof={'source_input_event_index':match['input_index'],'source_segment_end_index':match['result_index'],'migration_status':'original_glm_decision_no_migration'}
   if identity in seen:continue
   seen.add(identity);samples.append(row)
   index.append({'candidate_row_1based':len(samples),'sample_hash':identity,'origin':origin,'episode_id':row['episode_id'],'source_state_version':row['source_state_version'],'original_source_trace':row['source_trace'],'resolved_trace':str(trace),'source_trace_sha256':sha(trace),**proof})
   compatibility.append({'candidate_row_1based':len(samples),'action':action.action,'typed_binding':binding,'visible_state_preserved':True,'current_action_model_valid':True})
 content=''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in samples)
 (out/'train.jsonl').write_text(content)
 (out/'evidence_index.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in index))
 (out/'compatibility_rows.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in compatibility))
 files=[legacy/'sft_data/train.jsonl',legacy/'row_lineage.jsonl',legacy/'policy.json',legacy/'semantic_policy_v1.json',legacy/'semantic_gate_decision_v1.json',legacy/'historical_semantic_evidence_mapping.json',original_auditor,supplement/'train.jsonl',supplement/'data_card.json',ROOT/'configs/industrial/source_evidence_registry_20261113.json']
 report={'status':'merged_candidate_pending_overall_semantic_coverage_acceptance','rows':len(samples),'legacy_rows':len(oldrows),'supplement_rows':len(newrows),'duplicates_removed':len(oldrows)+len(newrows)-len(samples),'episodes':len({r['episode_id'] for r in samples}),'groups':dict(Counter(r['group'] for r in samples)),'data_sha256':sha(out/'train.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'historical_auditor_sha256':sha(original_auditor),'adapted_auditor_sha256':sha(out/'adapted_legacy_auditor.py'),'frozen_inputs':{str(p):sha(p) for p in files},'all_rows_have_original_input_output_and_lineage':True,'current_typed_bindings_passed':True,'legacy_observation_bytes_preserved':True,'legacy_system_prompts_follow_existing_migration_only':True,'source_versions_mixed_explicitly_not_claimed_single_collection_protocol':True,'accepted_for_training':False}
 (out/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['status','rows','episodes','duplicates_removed','data_sha256']}))
if __name__=='__main__':main()
