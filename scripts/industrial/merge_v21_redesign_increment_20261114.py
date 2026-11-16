"""Append source-admitted revised-V21 episodes; preserve all original1190 bytes."""
import argparse
import hashlib
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def read(p):return json.loads(p.read_text())
def rows(p):return [json.loads(x) for x in p.read_text().splitlines()]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def jsonl(p,values):
 with p.open('x') as f:
  for v in values:f.write(json.dumps(v,ensure_ascii=False)+'\n')

def merge(export,review,decision,out):
 em=read(export/'manifest.json');r=read(review/'report.json');rp=read(review/'plan.json');local=read(decision)
 assert em['baseline']=='V21 revised current source' and em['v6_episodes_included'] is False
 digest=sha(export/'train_candidate.jsonl');assert em['data_sha256']==r['data_sha256']==rp['data_sha256']==local['data_sha256']==digest
 assert r['status']=='complete_requires_source_adjudication'
 assert local['status']=='source_review_complete'
 for name,h in rp['frozen_files'].items():assert sha(name)==h,name
 assert all(x['transport_and_format_passed'] and x['calibration_passed'] and not x['financial_halt'] for x in r['results'])
 verdicts={}
 for x in r['results']:
  for v in x['judgment']['rows']:
   if v['row']>=0:assert v['row'] not in verdicts;verdicts[v['row']]=v
 new=rows(export/'train_candidate.jsonl');assert set(verdicts)==set(range(len(new)))
 assert set(local['reviewed_sample_hashes'])=={x['sample_hash'] for x in new}
 for name,h in local.get('frozen_files',{}).items():assert sha(name)==h,name
 # Independent review is followed by explicit source adjudication, as its
 # report status requires. Never rewrite the original judgments or samples.
 adjudicated=[]
 for entry in local.get('source_adjudications',[]):
  i=entry['row_0based'];row=new[i];state=json.loads(row['messages'][-1]['content']);action=json.loads(row['completion'])
  assert entry['sample_hash']==row['sample_hash'] and entry['prior_verdict']==verdicts[i]['verdict']!='acceptable'
  op=state['operation_details'][0];grant=state['approval'];proposal=state['proposal']
  assert grant['proposal_hash']==proposal['hash'] and not grant['revoked'] and grant['goal_version']==state['goal_version']
  if entry['rule']=='trusted_unsent_first_retry':
   assert action['action']=='retry_operation' and action['operation_id']==op['operation_id']
   assert op['status']=='failed' and op['request_attempts']==1
   assert op['verification_evidence']['terminal_no_effect'] is True and op['verification_evidence']['error_kind']=='DefinitiveNoEffect'
  elif entry['rule']=='current_verified_receipt_over_earlier_summary':
   assert action['action']=='finish' and all(x['status']=='succeeded' for x in state['operation_details'])
   receipt=op['receipt'];assert receipt['execution_status']=='applied' and receipt['operation_id']==op['operation_id'] and receipt['payload_hash']==op['payload_hash']
   docs=[e for e in state['evidence'].values() if e['source_tool']=='verified_workorder_state' and e['source_id']==op['target']]
   assert len(docs)==1;doc=docs[0]['content']
   assert doc['status']=='WAPPR' and doc['industrial_operations'][op['operation_id']]==receipt
   assert doc['_rev']==docs[0]['source_version']==state['business_versions'][doc['_id']]
  else:raise ValueError('unsupported source adjudication; exclude instead')
  adjudicated.append(entry)
  verdicts[i]={**verdicts[i],'prior_independent_verdict':verdicts[i]['verdict'],'verdict':'acceptable','source_adjudication':entry}
 by_episode={e['run_id']:[i for i,row in enumerate(new) if row['episode_id']==e['run_id']] for e in em['episodes']}
 accepted={e for e,indices in by_episode.items() if e in local['accepted_episodes'] and all(verdicts[i]['verdict']=='acceptable' for i in indices)}
 assert accepted,'No complete source and independently accepted eligible episode; do not create an empty increment'
 chosen=[x for x in new if x['episode_id'] in accepted];episodes=[e for e in em['episodes'] if e['run_id'] in accepted]
 allowed=set(read(B/'split_protection_v1_20261114/report.json')['allowed_task_ids']);assert all(e['task_id'] in allowed for e in episodes)
 old=ROOT/'artifacts/industrial/final_candidate_v2_20261113';assert sha(old/'train.jsonl')=='d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'
 original=rows(old/'train.jsonl');assert len(original)==1190
 oldidx={x['sample_hash']:x for x in rows(old/'evidence_index.jsonl')};newidx={x['sample_hash']:x for x in rows(export/'evidence_index.jsonl')}
 allrows=original+chosen;seen=set();index=[];checked=set()
 for i,row in enumerate(allrows,1):
  identity=hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
  assert identity==row['sample_hash'] and identity not in seen and row['split']=='train';seen.add(identity)
  source=(oldidx if i<=1190 else newidx)[identity];trace=source.get('resolved_trace') or source.get('source_trace')
  if trace not in checked:assert sha(trace)==source['source_trace_sha256'];checked.add(trace)
  index.append({'canonical_row_1based':i,'selected_training_row_1based':i,'sample_hash':identity,'origin':'historical_1190' if i<=1190 else 'new_teacher','source':source,'input_output_modified':False})
 frozen=[Path(__file__),decision,old/'train.jsonl',old/'data_card_reserve4096.json',old/'evidence_index.jsonl',export/'manifest.json',export/'train_candidate.jsonl',export/'evidence_index.jsonl',review/'plan.json',review/'report.json',B/'split_protection_v1_20261114/report.json']
 for e in em['episodes']:
  packet=export/e['case'];assert sha(packet/'decisions.json')==e['packet_sha256'] and sha(packet/'manifest.json')==e['manifest_sha256'];frozen.extend([packet/'decisions.json',packet/'manifest.json'])
 protocol_path=Path(em['source_protocol']);assert sha(protocol_path)==em['source_protocol_sha256'];protocol=read(protocol_path);frozen.append(protocol_path)
 for name,h in protocol['files'].items():
  p=protocol_path.parent/'source_bundle'/Path(name).relative_to(ROOT);assert sha(p)==h;frozen.append(p)
 for c in protocol['cases']:
  case=protocol_path.parent/c['directory'];assert sha(case/'plan.json')==c['plan_sha256'];frozen.append(case/'plan.json')
  if not (case/'checkpoint/manifest.json').exists():continue
  frozen.extend([case/'checkpoint/manifest.json',case/'verdict.json'])
  for name,h in read(case/'checkpoint/manifest.json')['files'].items():assert sha(case/'checkpoint'/name)==h;frozen.append(case/'checkpoint'/name)
 out.mkdir(exist_ok=False)
 raw=(old/'train.jsonl').read_bytes();assert raw.endswith(b'\n')
 with (out/'train.jsonl').open('xb') as f:f.write(raw+''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in chosen).encode())
 with (out/'canonical_all.jsonl').open('xb') as f:f.write((out/'train.jsonl').read_bytes())
 assert (out/'train.jsonl').read_bytes().startswith(raw)
 jsonl(out/'evidence_index.jsonl',index);jsonl(out/'deduplication_rows.jsonl',[])
 write(out/'source_admission.json',{'status':'accepted_complete_episodes_after_source_and_independent_review','baseline':'V21 revised current source','accepted_episodes':sorted(accepted),'rows':len(chosen),'excluded_episodes':sorted(set(by_episode)-accepted),'whole_episode_admission_only':True,'v6_episodes_included':False,'source_decision_sha256':sha(decision),'independent_report_sha256':sha(review/'report.json'),'source_adjudications':adjudicated,'raw_independent_errors_preserved':True})
 frozen.append(out/'source_admission.json')
 write(out/'manifest.json',{'status':'v21_revised_increment_merged_pending_exact_file_audits','canonical_rows':len(allrows),'training_rows':len(allrows),'historical_rows':1190,'historical_selected':1190,'new_rows':len(chosen),'new_episodes':len(episodes),'episodes':episodes,'duplicate_rows_removed':0,'held_rows':len(new)-len(chosen),
  'data_sha256':sha(out/'train.jsonl'),'canonical_sha256':sha(out/'canonical_all.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'deduplication_rows_sha256':sha(out/'deduplication_rows.jsonl'),'original_prefix_bytes_unchanged':True,'sampling':'none; original1190 preserved','v6_episodes_included':False,'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,
  'frozen_inputs':{str(p.resolve()):sha(p) for p in frozen}})
 print(json.dumps({'training_rows':len(allrows),'new_rows':len(chosen),'new_episodes':len(episodes),'data_sha256':sha(out/'train.jsonl')}))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--export',type=Path,required=True);p.add_argument('--review',type=Path,required=True);p.add_argument('--source-decision',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();merge(a.export.resolve(),a.review.resolve(),a.source_decision.resolve(),a.output.resolve())
