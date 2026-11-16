"""Local live status/bell only. No API calls, messages, retries or data acceptance."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import time
import sqlite3
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/data_diversity_revision_20261113'


def read(path):return json.loads(path.read_text())


def process_alive(process,directory):
    try:args=(Path('/proc')/str(process['pid'])/'cmdline').read_bytes().split(b'\0')
    except (OSError,KeyError):return False
    return str(directory).encode() in args and process.get('script','').encode() in args


def inspect(directory=None,now=None):
    now=time.time() if now is None else now
    if directory is None:directory=Path(read(BASE/'continuation_20261114.json')['current_pilot']['output'])
    directory=Path(directory).resolve();process=read(directory/'process.json')
    status={'directory':str(directory),'pid':process['pid'],'checked_unix':now,'accepted_for_training':False}
    results=[]
    report=directory/'report.json'
    if report.exists():
        try:data=read(report)
        except (OSError,ValueError):data=None
        if data is not None:
            results=data.get('results',[])
            ok=bool(results) and not data.get('stop') and all(x.get('score',{}).get('success') for x in results)
            status.update(running=False,health='completed' if ok else 'stopped',state='已完成，待审阅' if ok else '已停止，需要排查',stop=data.get('stop'),report=str(report))
    if 'running' not in status:
        alive=process_alive(process,directory);heartbeat=directory/'current_status.json';age=None
        try:age=max(0,now-read(heartbeat)['checked_unix'])
        except (OSError,ValueError,KeyError,TypeError):pass
        stale=age is None or age>30
        status.update(running=alive,health='stopped' if not alive else 'monitor_stale' if stale else 'running',
            state='进程已退出且没有完整报告' if not alive else '采集中，但监视心跳缺失或超过30秒' if stale else '正在采集',heartbeat_age_seconds=age)
        for p in sorted(directory.glob('case_*/verdict.json')):
            try:results.append(read(p))
            except (OSError,ValueError):pass
    status['finished_cases']=len(results)
    status['passed_cases']=sum(bool(x.get('score',{}).get('success')) for x in results)
    try:status['total_cases']=len(read(directory/'protocol.json')['cases'])
    except (OSError,ValueError,KeyError,TypeError):status['total_cases']=None
    if status.get('running'):
        for case in sorted(directory.glob('case_*')):
            if not (case/'started.json').exists() or (case/'summary.json').exists():continue
            try:
                plan=read(case/'plan.json')
                database=Path('/opt/industrial-runtime/runs')/plan['run_id']/'state.sqlite'
                with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=1) as db:
                    row=db.execute('SELECT lifecycle,snapshot_json,updated_at FROM task_snapshots WHERE task_id=?',('task',)).fetchone()
                if row:
                    snapshot=json.loads(row[1]);progress=snapshot.get('plan_progress') or {}
                    status['active_task']={'task_id':plan['public']['task_id'],'lifecycle':row[0],
                        'state_updated_at':row[2],'budget':snapshot.get('budget',{}),
                        'control_steps_completed':progress.get('index'),
                        'control_steps_total':len((snapshot.get('approved_plan') or {}).get('steps',[])) or None}
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):pass
            break
    failures=[x for x in results if not x.get('score',{}).get('success')]
    if failures:
        last=failures[-1];summary=last.get('summary',{});budget=summary.get('budget') or {}
        status['failure']={'task_id':last.get('task_id'),'lifecycle':summary.get('lifecycle'),'provider_failures':summary.get('provider_failures'),
            'api_calls':budget.get('api_calls'),'tokens':budget.get('tokens'),'unknown_usage_calls':budget.get('unknown_usage_calls'),'inflight':summary.get('inflight')}
    return status


def main():
    p=argparse.ArgumentParser(description='只读采集状态；可持续查看并在异常时发出本地终端响铃。')
    p.add_argument('--directory',type=Path);p.add_argument('--watch',action='store_true');p.add_argument('--bell',action='store_true')
    p.add_argument('--json',action='store_true');p.add_argument('--interval',type=float,default=5)
    a=p.parse_args()
    if not 1<=a.interval<=60:p.error('--interval must be between 1 and 60 seconds')
    previous=None
    try:
        while True:
            try:s=inspect(a.directory)
            except (OSError,ValueError,KeyError,TypeError) as e:
                s={'health':'unreadable','state':'无法读取状态：'+type(e).__name__,'running':False}
            stamp=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
            if a.json:print(json.dumps(s,ensure_ascii=False),flush=True)
            else:
                print(f"[{stamp}] {s['state']} | 已完成 {s.get('finished_cases','?')}/{s.get('total_cases','?')}，通过 {s.get('passed_cases','?')}",flush=True)
                if s.get('active_task'):
                    task=s['active_task'];budget=task['budget']
                    print(f"当前 {task['task_id']} | {task['lifecycle']} | API {budget.get('api_calls','?')} 次，协调决策 {budget.get('coordinator_steps','?')} 次，Token {budget.get('tokens','?')} | 状态更新 {task['state_updated_at']}",flush=True)
                if s.get('failure'):print('失败详情：'+json.dumps(s['failure'],ensure_ascii=False),flush=True)
            warning=s['health'] in {'stopped','monitor_stale','unreadable'}
            if a.bell and warning and previous!=s['health']:print('\a',end='',flush=True)
            previous=s['health']
            if not a.watch or not s['running']:return 2 if warning else 0
            time.sleep(a.interval)
    except KeyboardInterrupt:return 0


if __name__=='__main__':raise SystemExit(main())
