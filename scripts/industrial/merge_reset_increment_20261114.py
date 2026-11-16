"""Add the source-verified V6 increment without activating sampling or training.

This is a bounded partial coverage result, never acceptance of all mechanisms.
"""
import hashlib
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(x) for x in Path(p).read_text().splitlines()]
def write(p,v):
 with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def jsonl(p,v):
 with p.open('x') as f:
  for r in v:f.write(json.dumps(r,ensure_ascii=False)+'\n')
def main():
 old=ROOT/'artifacts/industrial/final_candidate_v2_20261113'
 export=B/'reset_source_export_v6_20261114';review=B/'reset_review_v6_20261114'
 em=read(export/'manifest.json');r=read(review/'report.json');plan=read(review/'plan.json')
 for name,h in plan['frozen_files'].items():assert sha(name)==h,name
 assert r['status']=='complete_requires_source_adjudication' and r['reviewed_rows']==42
 assert all(x['transport_and_format_passed'] and x['calibration_passed'] and not x['financial_halt'] for x in r['results'])
 assert len(r['results'])==len(plan['cases'])==25
 verdicts={}
 for c,result in zip(plan['cases'],r['results']):
  assert c['case_id']==result['case_id'] and c['rows']==result['rows']
  for x in result['judgment']['rows']:
   if x['row']>=0:
    assert x['row'] not in verdicts;verdicts[x['row']]=x
 assert set(verdicts)==set(range(42)) and all(x['verdict']=='acceptable' for x in verdicts.values())
 assert sha(export/'train_candidate.jsonl')==em['data_sha256']==r['data_sha256']==sha(plan['data'])
 assert sha(old/'train.jsonl')=='d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'
 historical=rows(old/'train.jsonl');new=rows(export/'train_candidate.jsonl');assert len(historical)==1190 and len(new)==42
 protection=read(B/'split_protection_v1_20261114/report.json');allowed=set(protection['allowed_task_ids'])
 frozen=[Path(__file__),old/'train.jsonl',old/'data_card_reserve4096.json',old/'evidence_index.jsonl',export/'manifest.json',export/'train_candidate.jsonl',export/'evidence_index.jsonl',review/'plan.json',review/'report.json',B/'reset_independent_audit_20261114/report.json',B/'split_protection_v1_20261114/report.json']
 for e in em['episodes']:
  packet=export/e['case'];assert sha(packet/'decisions.json')==e['packet_sha256'] and sha(packet/'manifest.json')==e['manifest_sha256']
  frozen.extend([packet/'decisions.json',packet/'manifest.json'])
 protocol_path=Path(em['source_protocol']);assert sha(protocol_path)==em['source_protocol_sha256'];protocol=read(protocol_path)
 frozen.extend([protocol_path,protocol_path.parent/'selection.json'])
 assert sha(protocol_path.parent/'selection.json')==protocol['selection_sha256']
 for name,h in protocol['files'].items():
  p=protocol_path.parent/'source_bundle'/Path(name).relative_to(ROOT);assert sha(p)==h;frozen.append(p)
 for c in protocol['cases']:
  case=protocol_path.parent/c['directory'];assert sha(case/'plan.json')==c['plan_sha256']
  v=read(case/'verdict.json');assert v['score']['success'] and not v['summary']['provider_failures'] and not v['summary']['inflight']
  cp=case/'checkpoint';manifest=read(cp/'manifest.json');frozen.extend([case/'plan.json',case/'verdict.json',cp/'manifest.json'])
  for name,h in manifest['files'].items():assert sha(cp/name)==h;frozen.append(cp/name)
 old_idx={r['sample_hash']:r for r in rows(old/'evidence_index.jsonl')};new_idx={r['sample_hash']:r for r in rows(export/'evidence_index.jsonl')}
 all_rows=historical+new;seen=set();index=[]
 for i,row in enumerate(all_rows,1):
  ident=hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
  assert ident==row['sample_hash'] and ident not in seen and row['split']=='train';seen.add(ident)
  origin='historical_1190' if i<=1190 else 'new_teacher';entry=(old_idx if i<=1190 else new_idx)[ident]
  trace=entry.get('resolved_trace') or entry.get('source_trace');assert trace and sha(trace)==entry['source_trace_sha256']
  if i>1190:assert entry['task_id'] in allowed
  index.append({'canonical_row_1based':i,'selected_training_row_1based':i,'sample_hash':ident,'origin':origin,'source':entry,'input_output_modified':False})
 out=B/'reset_additive_candidate_20261114';out.mkdir(exist_ok=False)
 raw=(old/'train.jsonl').read_bytes();assert raw.endswith(b'\n')
 with (out/'train.jsonl').open('xb') as f:f.write(raw+(export/'train_candidate.jsonl').read_bytes())
 assert (out/'train.jsonl').read_bytes()[:len(raw)]==raw
 with (out/'canonical_all.jsonl').open('xb') as f:f.write((out/'train.jsonl').read_bytes())
 jsonl(out/'evidence_index.jsonl',index);jsonl(out/'deduplication_rows.jsonl',[])
 write(out/'source_admission.json',{'status':'accepted_complete_episodes_after_source_and_independent_review','rows':42,'accepted_episodes':[e['run_id'] for e in em['episodes']],
  'independent_review':str(review/'report.json'),'independent_verdict_counts':{'acceptable':42},
  'source_review':'Exact V6 re-export rechecks immutable bundle/checkpoints, hard effects, train split, ledger HTTP200 actual usage, source input/output identities and typed delegation. Codex reviewed the visible 42 actions: exact workorder transitions and grant references, recovery certificate/COMP for 21, mismatched/revoked grant handling for 04/03, honest RECOVERY_EXHAUSTED handoff for29. No rejected action or failed episode fragment admitted.',
  'sampling':'none; all historical1190 retained, proposed938 not activated','overall_mechanism_coverage_accepted':False})
 frozen.append(out/'source_admission.json')
 write(out/'manifest.json',{'status':'bounded_increment_merged_pending_exact_file_checks_overall_coverage_incomplete','canonical_rows':len(all_rows),'training_rows':len(all_rows),
  'historical_rows':1190,'historical_selected':1190,'new_rows':42,'new_episodes':4,'episodes':em['episodes'],'duplicate_rows_removed':0,'held_rows':0,
  'data_sha256':sha(out/'train.jsonl'),'canonical_sha256':sha(out/'canonical_all.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'deduplication_rows_sha256':sha(out/'deduplication_rows.jsonl'),
  'sampling_policy':'retain_all_original1190_no_reweighting','original_prefix_bytes_unchanged':True,'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,
  'frozen_inputs':{str(p.resolve()):sha(p) for p in frozen}})
 print(json.dumps({'rows':len(all_rows),'new_rows':42,'new_episodes':4,'data_sha256':sha(out/'train.jsonl'),'overall_coverage_accepted':False}))
if __name__=='__main__':main()
