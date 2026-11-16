"""Merge only source-reviewed complete teacher episodes; freeze pending exact-file gates."""
import argparse,hashlib,json,collections,sys
from functools import lru_cache
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
@lru_cache(maxsize=None)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def rows(p):return list(map(json.loads,Path(p).read_text().splitlines()))
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def jsonl(p,v):p.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in v))
def main(exports,admission_path,sampling_path,out):
 admission=read(admission_path);sampling=read(sampling_path);protection=read(B/'split_protection_v1_20261114/report.json')
 assert admission['status']=='accepted_complete_episodes_after_source_and_independent_review'
 assert sampling['status']=='accepted_deterministic_sampling_before_dev42' and sampling['source_audit_sha256']==sha(B/'sampling_source_audit_v2_20261114/report.json')
 for name,h in {**admission['frozen_files'],**sampling['frozen_files']}.items():assert sha(name)==h,name
 baseline=ROOT/'artifacts/industrial/final_candidate_v2_20261113';card=read(baseline/'data_card_reserve4096.json');assert card['data_sha256']==sha(baseline/'train.jsonl')
 original=rows(baseline/'train.jsonl');assert len(original)==1190
 chosen=rows(B/'repetition_analysis_v4/representative_candidate.jsonl');old_ids={r['sample_hash'] for r in chosen};assert len(old_ids)==938
 old_index={r['sample_hash']:r for r in rows(baseline/'evidence_index.jsonl')}
 for entry in old_index.values():
  assert sha(entry['resolved_trace'])==entry['source_trace_sha256']
 accepted=set(admission['accepted_episodes']);allowed=set(protection['allowed_task_ids']);new=[];new_index={};episodes={};rejected=[];export_files=[]
 for directory in exports:
  manifest=read(directory/'manifest.json');assert manifest['data_sha256']==sha(directory/'train_candidate.jsonl')
  assert manifest['evidence_index_sha256']==sha(directory/'evidence_index.jsonl')
  export_files.extend([directory/'manifest.json',directory/'train_candidate.jsonl',directory/'evidence_index.jsonl'])
  for episode in manifest['episodes']:
   packet=directory/episode['case'];assert sha(packet/'decisions.json')==episode['packet_sha256'] and sha(packet/'manifest.json')==episode['manifest_sha256']
   export_files.extend([packet/'decisions.json',packet/'manifest.json'])
  idx={r['sample_hash']:r for r in rows(directory/'evidence_index.jsonl')}
  meta={e['run_id']:e for e in manifest['episodes']}
  for row in rows(directory/'train_candidate.jsonl'):
   episode=row['episode_id'];entry=idx[row['sample_hash']];task=entry['task_id']
   assert task==meta[episode]['task_id']
   if episode not in accepted or task not in allowed:rejected.append({'sample_hash':row['sample_hash'],'episode_id':episode,'task_id':task});continue
   assert episode in admission['episode_reviews']
   review=admission['episode_reviews'][episode];assert review['all_rows_acceptable_after_adjudication'] is True
   assert row['sample_hash'] in review['accepted_sample_hashes']
   assert sha(entry['source_trace'])==entry['source_trace_sha256']
   episodes[episode]=meta[episode];new.append(row);new_index[row['sample_hash']]=entry
 assert accepted==set(episodes),'Admission references missing export episodes'
 out.mkdir(parents=True,exist_ok=False);canonical=[];selected=[];index=[];seen=set();compatibility=[];duplicates=[]
 for origin,candidates in [('historical_1190',original),('new_teacher',new)]:
  for row in candidates:
   identity=hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
   assert identity==row['sample_hash'] and row['split']=='train'
   if identity in seen:
    duplicates.append({'sample_hash':identity,'episode_id':row['episode_id'],'origin':origin,
                       'source':old_index[identity] if origin=='historical_1190' else new_index[identity],
                       'reason':'identical_original_input_and_output_already_in_canonical'})
    continue
   seen.add(identity);state=json.loads(row['messages'][-1]['content']);action=Action.model_validate_json(row['completion'])
   assert state['state_version']==action.state_version==row['source_state_version'] and state['task_id']==action.task_id
   binding=validate_delegation(state,action) if action.action=='delegate_workorder' else None
   canonical.append(row);keep=origin=='new_teacher' or identity in old_ids
   if keep:selected.append(row)
   source=old_index[identity] if origin=='historical_1190' else new_index[identity]
   index.append({'canonical_row_1based':len(canonical),'selected_training_row_1based':len(selected) if keep else None,'sample_hash':identity,'origin':origin,'source':source,'input_output_modified':False})
   compatibility.append({'sample_hash':identity,'typed_binding':binding,'visible_query_limit':state.get('verification_query_limit'),'protocol_origin':origin})
 assert len(canonical)-len(selected)==252
 jsonl(out/'canonical_all.jsonl',canonical);jsonl(out/'train.jsonl',selected);jsonl(out/'evidence_index.jsonl',index);jsonl(out/'compatibility_rows.jsonl',compatibility)
 jsonl(out/'deduplication_rows.jsonl',duplicates)
 canonical_actions=collections.Counter(json.loads(r['completion'])['action'] for r in canonical);selected_actions=collections.Counter(json.loads(r['completion'])['action'] for r in selected)
 report={'status':'merged_source_admitted_pending_final_coverage_and_official_audit','canonical_rows':len(canonical),'training_rows':len(selected),'historical_rows':1190,'historical_selected':938,'new_rows':sum(e['origin']=='new_teacher' for e in index),'exported_new_rows_before_deduplication':len(new),'new_episodes':len(episodes),'episodes':list(episodes.values()),'duplicate_rows_removed':1190+len(new)-len(canonical),'held_rows':len(rejected),'canonical_actions':dict(canonical_actions),'training_actions':dict(selected_actions),'training_groups':dict(collections.Counter(r['group'] for r in selected)),'data_sha256':sha(out/'train.jsonl'),'canonical_sha256':sha(out/'canonical_all.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'deduplication_rows_sha256':sha(out/'deduplication_rows.jsonl'),'migration':'Existing historical migration only, raw teacher messages/actions untouched; historical query32 and current query4 remain explicit in each input.','uncompleted_or_scripted_episodes_admitted':False,'heldout_mechanisms_quarantined':17,'dev42_started':False,'test_started':False,'sft_started':False,'accepted_for_sft':False,
 'frozen_inputs':{str(p):sha(p) for p in [admission_path,sampling_path,baseline/'data_card_reserve4096.json',baseline/'train.jsonl',baseline/'evidence_index.jsonl',B/'split_protection_v1_20261114/report.json',Path(__file__),*export_files]}}
 write(out/'manifest.json',report);write(out/'held_rows.json',rejected);print(json.dumps({k:report[k] for k in ['canonical_rows','training_rows','new_rows','new_episodes','data_sha256']}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--exports',type=Path,nargs='+',required=True);p.add_argument('--admission',type=Path,required=True);p.add_argument('--sampling',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();main([p.resolve() for p in a.exports],a.admission.resolve(),a.sampling.resolve(),a.output.resolve())
