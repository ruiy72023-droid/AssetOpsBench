"""Export eligible complete episodes from the revised V21 batch, never V6."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from export_diversity_review_candidates_20261114 import export
ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def read(p):return json.loads(p.read_text())
def rows(p):return [json.loads(x) for x in p.read_text().splitlines()]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):
 with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def main(batch,raw,out):
 assert read(batch/'report.json')['baseline']=='V21'
 allowed=set(read(B/'split_protection_v1_20261114/report.json')['allowed_task_ids'])
 export(batch,raw,allowed_task_ids=allowed)
 original=read(raw/'manifest.json')
 included=[e for e in original['episodes'] if e['task_id'] in allowed]
 excluded=[e for e in original['episodes'] if e['task_id'] not in allowed]
 keep={e['run_id'] for e in included};samples=[r for r in rows(raw/'train_candidate.jsonl') if r['episode_id'] in keep]
 ids={r['sample_hash']:i for i,r in enumerate(samples,1)}
 index=[{**r,'row_1based':ids[r['sample_hash']]} for r in rows(raw/'evidence_index.jsonl') if r['sample_hash'] in ids]
 assert len(index)==len(samples)
 out.mkdir(exist_ok=False)
 for e in included:shutil.copytree(raw/e['case'],out/e['case'])
 for name,value in [('train_candidate.jsonl',samples),('evidence_index.jsonl',index)]:
  with (out/name).open('x') as f:
   for row in value:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 result={**original,'episodes':included,'rows':len(samples),
  'data_sha256':sha(out/'train_candidate.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),
  'engineering_only_episodes_excluded':excluded,
  'quarantined_tasks':[v['task_id'] for v in read(batch/'report.json')['results'] if v['task_id'] not in allowed],
  'export_tools_sha256':{str(p.resolve()):sha(p) for p in [Path(__file__),ROOT/'scripts/industrial/export_diversity_review_candidates_20261114.py']},'eligible_filter':'Exact split_protection allowed_task_ids; no change to heldout protection.',
  'raw_export_manifest':str(raw/'manifest.json'),'raw_export_manifest_sha256':sha(raw/'manifest.json'),
  'split_protection_sha256':sha(B/'split_protection_v1_20261114/report.json'),
  'baseline':'V21 revised current source','v6_episodes_included':False,'accepted_for_training':False}
 write(out/'manifest.json',result)
 print(json.dumps({'eligible_episodes':len(included),'eligible_rows':len(samples),'engineering_episodes_excluded':len(excluded),'failed_cases_excluded':len(original['held_cases'])}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--batch',type=Path,required=True);p.add_argument('--raw-export',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();main(a.batch.resolve(),a.raw_export.resolve(),a.output.resolve())
