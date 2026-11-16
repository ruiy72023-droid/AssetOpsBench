"""Audit all append-only attempts, including reused old counters and orphans."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.budget import Meter
from industrial_agent.state.store import Store


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--reconcile',action='store_true');parser.add_argument('--prefix',default='env_api_');args=parser.parse_args()
    if not args.prefix.startswith('env_') or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in args.prefix):raise ValueError('registered project prefix required')
    reports=[]
    for path in sorted(Path('/opt/industrial-runtime/runs').glob(args.prefix+'*/state.sqlite')):
        with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as connection:
            row=connection.execute('select snapshot_json,state_version from task_snapshots where task_id=?',('task',)).fetchone()
        if row is None:continue
        state=json.loads(row[0]);roles={};unknown=0;tokens=0;requests=0
        for trace in path.parent.glob('*.api.jsonl'):
            attempts=[];latest={}
            for index,line in enumerate(trace.read_text().splitlines()):
                event=json.loads(line);identity=event.get('request')
                if event['kind']=='request':
                    attempt={'request_counter':identity,'log_line':index+1,'requested_at':event['at'],'terminal':None,'usage':None}
                    attempts.append(attempt);latest[identity]=attempt
                elif event['kind'] in {'raw_response','response','failure','http_error'} and identity in latest:
                    attempt=latest[identity];attempt['terminal']=event['kind']
                    if event.get('validated_usage') is not None:attempt['usage']=event['validated_usage']
                    if event['kind']=='response':attempt['response_model']=event.get('response_model')
                    elif event['kind']=='raw_response':attempt['response_model']=event.get('data',{}).get('model')
            known=[a for a in attempts if a['usage'] is not None]
            missing=[{k:a[k] for k in ['request_counter','log_line','requested_at','terminal']} for a in attempts if a['usage'] is None]
            total=sum(a['usage']['total_tokens'] for a in known)
            roles[trace.stem]={'requests':len(attempts),'known_usage_requests':len(known),'unknown_attempts':missing,'reported_tokens':total,
                'response_models':sorted({a['response_model'] for a in known if a.get('response_model')})}
            unknown+=len(missing);tokens+=total;requests+=len(attempts)
        if args.reconcile:
            if state['lifecycle']=='RUNNING':raise ValueError('stop writers before reconciliation')
            # Same per-run session lock as Runtime/reset, so this cannot race an
            # active model request. Counters only increase; reservations remain.
            from industrial_agent.environment.run import RunEnvironment
            with RunEnvironment(path.parent.name).session():
                store=Store(path,ephemeral=True)
                try:
                    delta=max(0,unknown-store.load_task('task')['budget']['unknown_usage_calls'])
                    if delta:Meter(store,'task').add(unknown_usage_calls=delta)
                    state=store.load_task('task')
                finally:store.close()
        reports.append({'run_id':path.parent.name,'lifecycle':state['lifecycle'],'budget':state['budget'],'requests':requests,
            'reported_tokens':tokens,'unknown_usage_requests':unknown,'cost':None,'roles':roles})
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:json.dump({'scope':'registered '+args.prefix+'* runs; standalone probes separate; in-flight requests reported unknown at audit time',
        'reports':reports,'requests':sum(r['requests'] for r in reports),'reported_tokens':sum(r['reported_tokens'] for r in reports),
        'unknown_usage_requests':sum(r['unknown_usage_requests'] for r in reports),'cost':None},stream,ensure_ascii=False,indent=2)
    print(json.dumps({'runs':len(reports),'requests':sum(r['requests'] for r in reports),'unknown_usage_requests':sum(r['unknown_usage_requests'] for r in reports),'output':str(output),'cost':None}))


if __name__=='__main__':main()
