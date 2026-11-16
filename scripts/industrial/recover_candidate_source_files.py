"""Recover only historical trace/API evidence to a new isolated directory."""
import argparse,hashlib,json,tarfile
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
 root=Path(__file__).resolve().parents[2]
 candidate=root/'artifacts/industrial/workorder_intent_candidate_v3_20261110/sft_data/train.jsonl'
 rows=[json.loads(l) for l in candidate.read_text().splitlines()]
 runs={r['episode_id'] for r in rows}
 backup=Path('/opt/data/private/industrial-persistent/backups/20261106_012209/runtime')
 raw=(backup/'files_manifest.json').read_bytes();index={x['path']:x for x in json.loads(raw)['files']}
 wanted={f'runs/{run}/{name}' for run in runs for name in ['trace.jsonl','coordinator.api.jsonl']}
 if not wanted.issubset(index):raise ValueError('backup index does not cover all candidate source files')
 recovered={}
 with tarfile.open(backup/'runtime_rag.tar.gz','r|gz') as archive:
  for member in archive:
   key=member.name.removeprefix('./').removeprefix('checkpoint/')
   if key not in wanted:continue
   if key in recovered or not member.isfile():raise ValueError('duplicate or non-file evidence')
   data=archive.extractfile(member).read();h=hashlib.sha256(data).hexdigest()
   if h!=index[key]['sha256'] or len(data)!=index[key]['bytes']:raise ValueError('source backup digest mismatch')
   # Write explicitly selected names, never use tar extraction paths.
   run,name=key.split('/')[1:];target=out/run/name;target.parent.mkdir(exist_ok=True)
   with target.open('xb') as f:f.write(data)
   if hashlib.sha256(target.read_bytes()).hexdigest()!=h:raise ValueError('readback mismatch')
   recovered[key]={'path':str(target.resolve()),'sha256':h,'bytes':len(data)}
 if set(recovered)!=wanted:raise ValueError('archive missing indexed source evidence')
 report={'status':'verified_isolated_source_evidence_not_runtime_restore','candidate_sha256':hashlib.sha256(candidate.read_bytes()).hexdigest(),'episodes':len(runs),'files':recovered,'backup_index_sha256':hashlib.sha256(raw).hexdigest(),'original_source_paths_unchanged':True,'business_databases_restored':False,'data_accepted':False}
 (out/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'episodes':len(runs),'files':len(recovered),'verified':True}))
if __name__=='__main__':main()
