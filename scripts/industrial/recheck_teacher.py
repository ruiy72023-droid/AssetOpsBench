"""Versioned, read-only live DB/trace recheck; never rewrite frozen verdicts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from industrial_agent.benchmark import read_run, score_run, SCORER_VERSION


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--episodes', required=True)
    p.add_argument('--dataset', required=True)
    p.add_argument('--output', required=True)
    a=p.parse_args()
    out=Path(a.output);out.mkdir(parents=True, exist_ok=False)
    manifest=json.loads(Path(a.episodes).read_text())
    specs={s['task_id']:s for s in map(json.loads, (Path(a.dataset)/'private.jsonl').read_text().splitlines())}
    protected=[Path(a.episodes),Path(a.episodes).parent/'summary.json',Path(a.episodes).parent.parent/'sft_data/data_card.json',Path(a.episodes).parent.parent/'sft_data/train.jsonl']
    before={str(p):sha(p) for p in protected}
    rows=[]
    for episode in manifest['episodes']:
        bundle=read_run(episode['run_id'])
        result=score_run(bundle,specs[episode['task_id']])
        old_raw=Path(episode['artifact_raw_path'])
        # These stable sources establish that rechecking did not resume a task.
        if old_raw.exists():
            original=json.loads(old_raw.read_text())
            raw_match={k:original[k]==bundle[k] for k in ('state','device','workorders','operations','trace')}
        else:
            raw_match=None
        row={**result,'task_id':episode['task_id'],'run_id':episode['run_id'],
             'group':episode['group'],'original_success':episode['independent_success'],
             'original_runner_error':episode.get('infrastructure_or_runner_error'),
             'original_raw_match':raw_match,'trace_sha256':sha(episode['trace']),
             'failed_checks':[k for k,v in result['checks'].items() if not v]}
        rows.append(row)
        (out/(episode['task_id']+'.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2))
        if not episode['independent_success']:
            (out/(episode['task_id']+'.raw.json')).write_text(json.dumps(bundle,ensure_ascii=False))
        print(json.dumps({'completed':len(rows),'task':episode['task_id'],'success':result['success'],'malformed':result['malformed_write_proposals']}),flush=True)
    after={str(p):sha(p) for p in protected}
    if before!=after:raise ValueError('frozen source changed during read-only recheck')
    report={'scorer_version':SCORER_VERSION,'scorer_sha256':sha(Path(__file__).resolve().parents[2]/'src/industrial_agent/benchmark.py'),
            'n':len(rows),'success_count':sum(r['success'] for r in rows),'source_hashes':before,
            'frozen_sources_unchanged':True,'live_couch_sqlite_trace':True,'results':rows,
            'changed_verdicts':[r['task_id'] for r in rows if r['success']!=r['original_success']],
            'malformed_proposals':sum(r['malformed_write_proposals'] for r in rows),
            'group_success_counts':dict(Counter(r['group'] for r in rows if r['success'])),
            'training_data_not_reexported':True}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
