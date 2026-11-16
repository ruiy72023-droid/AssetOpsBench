"""Incremental, read-only diagnosis of completed dev episodes; no score edits."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time


def main():
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True)
    p.add_argument('--watch-pid',type=int,required=True);a=p.parse_args()
    source=Path(a.source);out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
    records={}
    while True:
        changed=False
        for path in sorted(source.glob('v2*.json')):
            if path.name.endswith('.raw.json') or path.name in records:continue
            try:episode=json.loads(path.read_text())
            except json.JSONDecodeError:continue
            trace_path=Path(episode['trace'])
            if not trace_path.is_relative_to('/opt/industrial-runtime/runs') or trace_path.name!='trace.jsonl':raise ValueError('unexpected project trace path')
            trace=[json.loads(line) for line in trace_path.read_text().splitlines()]
            actions=[t['action']['action'] for t in trace if t['kind']=='coordinator_action']
            rejected=[t for t in trace if t['kind']=='action_rejected']
            categories=Counter()
            for t in rejected:
                error=t.get('error','').lower()
                if 'task_id: missing' in error or 'state_version: missing' in error:categories['missing_required_action_identity']+=1
                elif 'stale' in error or 'revoked' in error:categories['stale_proposal_or_authorization']+=1
                else:categories[t.get('error_kind','unclassified')]+=1
            raw_path=Path(episode['artifact_raw_path']);raw=json.loads(raw_path.read_text()) if raw_path.exists() else {}
            row={'task_id':episode['task_id'],'group':episode['group'],'run_id':episode['run_id'],
                 'success':episode['success'],'lifecycle':episode.get('lifecycle'),
                 'stop_reason':raw.get('state',{}).get('outcome'),'budget':episode.get('budget'),
                 'action_counts':dict(Counter(actions)),'rejected_actions':len(rejected),'rejection_categories':dict(categories),
                 'source_result_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                 'source_trace_sha256':hashlib.sha256(trace_path.read_bytes()).hexdigest(),
                 'causal_claim':'Observed failure patterns only; model size is not isolated by this experiment.'}
            records[path.name]=row;(out/path.name).write_text(json.dumps(row,ensure_ascii=False,indent=2));changed=True
            print(json.dumps({'task':row['task_id'],'success':row['success'],'rejections':row['rejected_actions'],'categories':row['rejection_categories']}),flush=True)
        proc=Path('/proc')/str(a.watch_pid)
        alive=proc.exists() and (proc/'stat').read_text().split()[2]!='Z'
        if changed or not alive:
            summary={'completed':len(records),'success_count':sum(r['success'] for r in records.values()),
                     'groups_observed':dict(Counter(r['group'] for r in records.values())),
                     'rejection_categories':dict(sum((Counter(r['rejection_categories']) for r in records.values()),Counter())),
                     'observed_rows':list(records.values()),'original_results_unchanged':True,'database_writes':False,
                     'model_size_causally_established':False,'baseline_still_running':alive}
            (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        if not alive:break
        if b'run_benchmark.py' not in (proc/'cmdline').read_bytes():raise ValueError('baseline PID identity changed')
        time.sleep(60)


if __name__=='__main__':main()
