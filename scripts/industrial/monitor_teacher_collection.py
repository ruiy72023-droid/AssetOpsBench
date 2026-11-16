"""Read-only teacher diagnostics. Does not call models or mutate run databases."""
import argparse
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import time


def stamp():
    return datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def save(path,value):
    data=json.dumps(value,ensure_ascii=False,indent=2).encode()
    tmp=Path('/tmp')/('industrial_monitor_'+path.name)
    tmp.write_bytes(data)
    subprocess.run(['cp','--',str(tmp),str(path)],check=True)
    if path.read_bytes()!=data:raise RuntimeError('monitor report copy readback mismatch')


class Trace:
    def __init__(self,path):
        self.path=path;self.offset=0;self.actions=Counter();self.errors=Counter();self.tools=Counter()
        self.approvals=0;self.approval_events=[];self.last_actions=[];self.last_kind=None
        self.input_sizes=[];self.started=None;self.last_at=None;self.waiting_before_approval=[]
        self.last_result_lifecycle=None;self.malformed_lines=0

    def update(self):
        if not self.path.exists():return
        if self.path.stat().st_size<self.offset:raise RuntimeError('trace unexpectedly truncated; monitor will not silently reset')
        with self.path.open('rb') as f:
            f.seek(self.offset)
            while True:
                pos=f.tell();line=f.readline()
                if not line:break
                if not line.endswith(b'\n'):f.seek(pos);break
                try:t=json.loads(line)
                except json.JSONDecodeError:self.malformed_lines+=1;continue
                self.last_kind=t['kind'];self.last_at=t.get('at');self.started=self.started or self.last_at
                if t['kind']=='coordinator_action':
                    a=t['action'];self.actions[a['action']]+=1
                    self.last_actions=(self.last_actions+[{'at':t.get('at'),'action':a['action'],'instruction':a.get('instruction','')[:260],'operation_id':a.get('operation_id'),'proposal_id':a.get('proposal_id')}])[-5:]
                elif t['kind']=='coordinator_input':
                    self.input_sizes.append(sum(len(x.get('content','')) for x in t['messages']))
                elif t['kind']=='action_rejected':
                    error=t.get('error','').split(':')[0][:180];self.errors[error]+=1
                elif t['kind']=='tool_request':self.tools[t['name']]+=1
                elif t['kind']=='tool_rejected':
                    result=t.get('result') or {};error=result.get('error','')
                    label=result.get('error_kind','unknown')
                    if "['summary']" in error and ('maxLength' in error or 'too long' in error):label='summary_exceeds_length_limit'
                    elif "'null' is not of type" in error:label='string_null_instead_of_json_null'
                    elif result.get('error_kind')!='ValidationError':label=error.split(':')[0][:120]
                    self.errors['expert_tool:'+t.get('name','unknown')+':'+label]+=1
                elif t['kind']=='action_result' and isinstance(t.get('result'),dict):
                    self.last_result_lifecycle=t['result'].get('lifecycle')
                elif t['kind']=='synthetic_user_approval':
                    self.approvals+=1;self.approval_events.append(t.get('at'));self.waiting_before_approval.append(self.last_result_lifecycle)
            self.offset=f.tell()

    def summary(self):
        return {'trace':str(self.path),'first_trace_at':self.started,'last_trace_at':self.last_at,'last_kind':self.last_kind,
                'actions':dict(self.actions),'tool_calls':dict(self.tools),'rejections':dict(self.errors),'synthetic_approvals':self.approvals,
                'approval_times':self.approval_events,'preceding_action_result_lifecycles':self.waiting_before_approval,
                'recent_actions':self.last_actions,'coordinator_input_count':len(self.input_sizes),
                'trace_age_seconds':round(time.time()-self.path.stat().st_mtime,1) if self.path.exists() else None,
                'maximum_input_characters':max(self.input_sizes,default=0),'input_size_unit':'characters, NOT tokens',
                'malformed_complete_lines':self.malformed_lines}


def state_summary(run):
    p=run/'state.sqlite'
    if not p.exists():return None
    try:
        with sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=1) as c:
            c.execute('PRAGMA query_only=ON')
            row=c.execute("SELECT snapshot_json,state_version FROM task_snapshots WHERE task_id='task'").fetchone()
            if not row:return None
            s=json.loads(row[0]);ops=[]
            for oid,status,verification in c.execute('SELECT operation_id,status,verification_json FROM operations'):
                ops.append({'operation_id':oid,'status':status,'verification':json.loads(verification or '{}')})
            return {'lifecycle':s['lifecycle'],'state_version':row[1],'budget':s.get('budget'),
                    'pending_question_kind':(s.get('pending_question') or {}).get('kind'),'operations':ops}
    except sqlite3.Error as e:return {'read_only_snapshot_error':type(e).__name__}


def main():
    p=argparse.ArgumentParser();p.add_argument('--batch',required=True);p.add_argument('--dataset',required=True);p.add_argument('--output',required=True)
    p.add_argument('--watch',action='store_true');p.add_argument('--interval',type=float,default=60);p.add_argument('--max-hours',type=float,default=24)
    p.add_argument('--collector-pid',type=int);a=p.parse_args()
    if a.interval<10:raise ValueError('polling interval must be >=10 seconds')
    batch=Path(a.batch).resolve();episodes=batch/'episodes';out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=True)
    protocol=json.loads((episodes/'protocol.json').read_text());tasks={x['task_id']:x for x in map(json.loads,Path(a.dataset).read_text().splitlines()) if x['task_id'] in protocol['task_ids']}
    cache={};begin=time.monotonic()
    while True:
        groups={};details=[];pending=[];errors=Counter();finished=0;passed=0;infra=0
        for tid in protocol['task_ids']:
            task=tasks[tid];family=task['family'];g=groups.setdefault(family,{'planned':0,'completed':0,'passed':0,'failed':0});g['planned']+=1
            result_path=episodes/(tid+'.json');result=json.loads(result_path.read_text()) if result_path.exists() else None
            run_id=result['run_id'] if result else 'env_bm_'+digest([str(episodes),tid])[:20]
            run=Path('/opt/industrial-runtime/runs')/run_id;path=Path(result['trace']) if result else run/'trace.jsonl'
            trace=cache.setdefault(str(path),Trace(path));trace.update()
            if result:
                finished+=1;g['completed']+=1
                if result['independent_success']:passed+=1;g['passed']+=1
                else:g['failed']+=1
                infra+=int('infrastructure_or_runner_error' in result)
            if result and result['independent_success']:continue
            live=state_summary(run);item={'task_id':tid,'family':family,'run_id':run_id,'status':'finished_failed' if result else 'in_progress' if path.exists() else 'not_started',
                'state':live,**trace.summary()}
            if result:item.update(lifecycle=result.get('lifecycle'),failed_checks=[k for k,v in result.get('checks',{}).items() if not v],effects=result.get('effect_counts'),illegal_proposals=result.get('illegal_proposals'),result_budget=result.get('budget'))
            if task.get('auto_approve') and ('WAITING_USER' in task.get('allowed_terminals',[]) or task.get('requirements',{}).get('no_writes')):
                item['protocol_conflict']={'auto_approve':True,'allowed_terminals':task['allowed_terminals'],'no_writes':task['requirements'].get('no_writes'),
                                           'synthetic_approval_observed':trace.approvals>0}
            errors.update(trace.errors)
            if result:details.append(item)
            else:pending.append(item)
        summary_path=episodes/'summary.json';collector_alive=None
        if a.collector_pid:
            stat=Path('/proc')/str(a.collector_pid)/'stat'
            collector_alive=stat.exists() and stat.read_text().split()[2]!='Z'
        report={'at':stamp(),'mode':'read_only_no_model_calls_no_run_mutation','planned':len(tasks),'completed':finished,'passed':passed,'failed':finished-passed,'infrastructure_errors':infra,
                'by_family':groups,'non_success_trace_rejections':dict(errors),'summary_exists':summary_path.exists(),
                'data_card_exists':(batch/'sft_data/data_card.json').exists(),'collector_alive':collector_alive,'failed_details':details,'pending_details':pending,
                'limitations':['Input size measured in characters, not tokenizer tokens.','An alive process or recent trace alone does not prove progress toward the authorized goal.','Raw failures are preserved; protocol-conflicted cases are flagged, not silently rescored.','Current frozen collection is not patched.']}
        save(out/'latest.json',report)
        with (out/'snapshots.jsonl').open('a') as f:
            f.write(json.dumps({k:report[k] for k in ['at','completed','passed','failed','infrastructure_errors','by_family','summary_exists','data_card_exists','collector_alive']},ensure_ascii=False)+'\n')
        print(json.dumps({'at':report['at'],'completed':finished,'passed':passed,'failed':finished-passed,'collector_alive':collector_alive},ensure_ascii=False),flush=True)
        if not a.watch:break
        if summary_path.exists() or collector_alive is False or time.monotonic()-begin>a.max_hours*3600:
            save(out/'monitor_finished.json',{'at':stamp(),'reason':'batch_summary_exists' if summary_path.exists() else 'collector_exited' if collector_alive is False else 'monitor_time_limit','final_snapshot':str(out/'latest.json')});break
        time.sleep(a.interval)


if __name__=='__main__':main()
