"""Validate a deterministic selection; recurrence means reweighting, not equality."""
import hashlib,json,sys,collections
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from analyze_verification_diversity_20261113 import decision_state,fingerprint
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 out=B/'sampling_source_audit_v2_20261114';out.mkdir(exist_ok=False)
 data=ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl';rows=list(map(json.loads,data.read_text().splitlines()));base=B/'repetition_analysis_v4'
 selected=list(map(json.loads,(base/'representative_candidate.jsonl').read_text().splitlines()));kept={r['sample_hash'] for r in selected};blocks=json.loads((base/'verification_blocks.json').read_text());covered=set();reports=[]
 assert len(rows)==1190 and len(selected)==938
 for block in blocks:
  ids=block['rows_1based'];signatures=set();phases=[];counts=[]
  for index in ids:
   row=rows[index-1];state,action,oid=decision_state(row);assert action['action']=='verify_operation'
   count=state['verification_query_counts'].get(oid);limit=state['verification_query_limit'];assert limit==32 and (count is None or type(count)is int and 0<=count<limit)
   phase='unrecorded_initial' if count is None else 'initial' if count==0 else 'early' if count<=2 else 'below_limit' if count<limit else 'at_limit' if count==limit else 'over_limit'
   if count is not None:
    state['verification_query_counts'].pop(oid,None);state['target_verification_count_phase']=phase
   signature=fingerprint({'state':state,'action':{k:v for k,v in action.items() if k not in ['state_version','instruction']}})
   signatures.add(signature);phases.append(phase);counts.append(0 if count is None else count);covered.add(index)
  assert len(signatures)==1 and next(iter(signatures))==block['business_state_signature']
  expected=sorted(set([ids[0],ids[len(ids)//2],ids[-1]]));assert expected==block['representative_rows_1based']
  assert all(rows[i-1]['sample_hash'] in kept for i in expected)
  reports.append({'episode_id':block['episode_id'],'rows_1based':ids,'representatives_1based':expected,'count_range':[min(counts),max(counts)],'policy_phase':phases[0],'business_evidence_authorization_states_unchanged':True})
 omitted=[]
 for i,row in enumerate(rows,1):
  if row['sample_hash'] not in kept:
   assert i in covered and json.loads(row['completion'])['action']=='verify_operation';omitted.append(i)
  elif json.loads(row['completion'])['action']!='verify_operation':assert row['sample_hash'] in kept
 assert len(omitted)==252
 orig={r['sample_hash']:r for r in rows};assert all(orig[r['sample_hash']]==r for r in selected)
 result={'status':'source_checked_sampling_policy_pending_independent_review','baseline_rows':1190,'selected_baseline_rows':938,'omitted_from_training_view':252,'all_original_rows_and_traces_preserved':True,'all_nonverification_actions_preserved':True,'all_distinct_projected_business_evidence_authorization_states_preserved':True,'all_first_middle_last_and_threshold_phases_preserved':True,'historical_visible_query_limit':32,'current_query_limit':4,'current_protocol_bounded_demonstrations_required':True,
 'interpretation':'Intentional training frequency reduction for recurring verification in the same business state/query policy phase. Inputs are not identical, counters and wording remain original, and complete episodes/traces remain in the canonical archive. No inference-time action skipping or retroactive query-limit change.',
 'new_weighted_loss_implementation':False,'dev_or_test_results_used':False,'official_exact_file_audit_still_required':True,'blocks':reports,
 'files':{str(data):sha(data),str(base/'representative_candidate.jsonl'):sha(base/'representative_candidate.jsonl'),str(base/'verification_blocks.json'):sha(base/'verification_blocks.json'),str(Path(__file__)):sha(__file__)}}
 (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k not in ['blocks','files']}))
if __name__=='__main__':main()
