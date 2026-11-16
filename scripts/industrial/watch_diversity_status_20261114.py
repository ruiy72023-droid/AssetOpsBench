"""Read-only process/report watcher; writes status, never restarts or accepts data."""
import argparse,hashlib,json,time
from pathlib import Path


def save(path,value):
    tmp=path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');tmp.replace(path)


def watch(out):
    process=json.loads((out/'process.json').read_text());pid=process['pid'];root=out.parent
    while True:
        command=Path('/proc')/str(pid)/'cmdline'
        try:args=command.read_bytes().split(b'\0');alive=str(out).encode() in args and process['script'].encode() in args
        except OSError:alive=False
        status={'output':str(out),'pid':pid,'running':alive,'checked_unix':time.time(),'accepted_for_training':False}
        report=out/'report.json';data=None
        if report.exists():
            try:data=json.loads(report.read_text())
            except (ValueError,OSError):pass
        if data is not None:
            status.update(running=False,status=data['status'],stop=data.get('stop'),report_sha256=hashlib.sha256(report.read_bytes()).hexdigest(),cases=[{'task_id':x['task_id'],'hard_success':x['score']['success'],'lifecycle':x['summary']['lifecycle'],'unknown_usage_calls':(x['summary'].get('budget') or {}).get('unknown_usage_calls'),'inflight':x['summary'].get('inflight')} for x in data.get('results',[])])
        elif not alive:status['status']='process_ended_without_complete_report_requires_review'
        else:status['status']='running'
        save(out/'current_status.json',status)
        continuation=root/'continuation_20261114.json'
        try:
            c=json.loads(continuation.read_text())
            if c.get('current_pilot',{}).get('output')==str(out):
                c['current_pilot_status']=status;c['status']='teacher_pilot_v5_'+status['status'];save(continuation,c)
        except (OSError,ValueError):pass
        if not status['running']:return
        time.sleep(5)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);a=p.parse_args();watch(a.output.resolve())
