"""Export source-reviewed decisions to a supplemental CANDIDATE, never accept SFT."""
import argparse,hashlib,json
from pathlib import Path

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser();p.add_argument('--reviews',required=True);p.add_argument('--output',required=True);a=p.parse_args();base=Path(a.reviews);out=Path(a.output)
 combined=json.loads((base/'source_adjudication.json').read_text())['reviews']
 for report in base.glob('*_source_adjudication.json'):combined.append(json.loads(report.read_text()))
 samples=[];seen=set();episodes=[];sources={str(p.resolve()):sha(p) for p in [base/'source_adjudication.json',*base.glob('*_source_adjudication.json')]}
 for report in combined:
  case=report['case'];packet=base/case/'decisions.json';manifest=base/case/'manifest.json';m=json.loads(manifest.read_text())
  if sha(packet)!=report['packet_sha256'] or not m['checkpoint_verified']:raise ValueError('review packet changed')
  rows=json.loads(packet.read_text())
  if len(rows)!=len(report['decisions']):raise ValueError('review cardinality mismatch')
  trace=next(n for n in m['files'] if n.endswith('/trace.jsonl'))
  for path,h in m['files'].items():
   if sha(Path(path))!=h:raise ValueError('review source changed')
  for row,decision in zip(rows,report['decisions']):
   if decision['decision']!='acceptable_for_this_visible_state' or row['action_line']!=decision['action_line']:raise ValueError('unreviewed or rejected decision')
   messages=row['input']['messages'];completion=json.dumps(row['action'],ensure_ascii=False,separators=(',',':'))
   identity=hashlib.sha256(json.dumps([messages,completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
   if identity in seen:continue
   seen.add(identity);samples.append({'messages':messages,'completion':completion,'split':'train','episode_id':m['run_id'],'group':m['group'],'teacher_model':m['models']['coordinator'],'source_trace':trace,'source_state_version':row['action']['state_version'],'sample_hash':identity})
  episodes.append(m['run_id']);sources[str(manifest.resolve())]=sha(manifest);sources[str(packet.resolve())]=sha(packet)
 out.mkdir(parents=True,exist_ok=False)
 data=''.join(json.dumps(s,ensure_ascii=False)+'\n' for s in samples);(out/'train.jsonl').write_text(data)
 card={'status':'source_reviewed_supplement_candidate_not_accepted_for_sft','decision_count':len(samples),'verified_episode_count':len(set(episodes)),'cases':[r['case'] for r in combined],'data_sha256':hashlib.sha256(data.encode()).hexdigest(),'source_files':sources,'group':'v2_revision','family':'boundary_control_v2','independent_heldout_family':False,'data_accepted':False,'not_merged_into_1170_candidate':True,'requires':['independent overall data and coverage decision','final protocol compatibility audit','official Verl template/mask/no-truncation audit','full task budget and current 4B base dev separately']}
 (out/'data_card.json').write_text(json.dumps(card,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'decisions':len(samples),'episodes':len(set(episodes)),'status':card['status']}))
if __name__=='__main__':main()
