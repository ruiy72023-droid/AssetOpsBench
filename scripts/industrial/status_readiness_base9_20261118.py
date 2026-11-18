"""Read-only dev9 status viewer; no runtime imports, API calls or state changes."""
import argparse,json,os
from pathlib import Path
DEFAULT=Path('/opt/data/private/AssetOpsBench/artifacts/industrial/normal_primary_20261117/base9_readiness_4b_direct_v1')
def read(path):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return None

def recent_events(path):
    try:
        with path.open('rb') as f:
            f.seek(0,2);length=f.tell();start=max(0,length-2*1024*1024);f.seek(start);data=f.read()
        if start:data=data.partition(b'\n')[2]
        if not data.endswith(b'\n'):data=data.rpartition(b'\n')[0]
        events=[]
        for line in data.splitlines():
            try:events.append(json.loads(line))
            except ValueError:pass
        return events
    except OSError:return []

def main(directory):
    plan=read(directory/'plan.json')
    if not plan:raise SystemExit('找不到plan.json：'+str(directory))
    launch=read(directory/'execution_launch.json') or {};exit_record=read(directory/'execution_process_exit.json')
    pid=launch.get('pid');alive=False
    if pid and not exit_record:
        try:
            os.kill(pid,0)
            argv=Path(f'/proc/{pid}/cmdline').read_bytes().rstrip(b'\0').decode().split('\0')
            bound=Path(argv[argv.index('--out')+1]).resolve() if '--out' in argv else None
            alive=bound==directory.resolve() and any(Path(a).name=='prepare_readiness_base9_20261118.py' for a in argv)
        except OSError:pass
    pause=read(directory/'QUALITY_PAUSE.json');stop=read(directory/'STOP_REQUESTED.json');summary=read(directory/'summary.json')
    status='已暂停' if pause else '已有STOP' if stop else '执行中' if alive else '执行器已退出' if exit_record else '暂无活动执行器'
    print(f"轮次：{plan['operation_id']}\n状态：{status}；执行器PID：{pid or '-'}；模型：{plan['model']}")
    completed=passed=0;live_details=[]
    for i,case in enumerate(plan['cases'],1):
        result=read(directory/f'case_{i:02d}'/'result.json');run=Path('/opt/industrial-runtime/runs')/case['run_id'];trace=run/'trace.jsonl'
        if result:
            completed+=1;passed+=bool(result.get('success'))
            label='程序通过（待独立审阅）' if result.get('success') else '连续无效动作达上限' if result.get('termination_category')=='invalid_action_streak' else result.get('execution_disposition') or result.get('lifecycle','未完成')
        elif trace.exists():
            label='进行中' if alive and not pause and not stop else '已启动、尚无完整结果'
            events=recent_events(trace)
            if events:
                latest=events[-1];action=next((e for e in reversed(events) if e.get('kind')=='coordinator_action'),None)
                live_details.append(f"第{i}项最新事件：{latest.get('at','')}  {latest.get('kind','')}")
                if action:
                    value=action['action'];live_details.append(f"最近协调动作：{value['action']}；{value.get('instruction','')[:180]}")
                live_details.append('实时轨迹：'+str(trace))
        else:label='未启动'
        print(f"  {i}. {case['public']['task_id']}: {label}")
    print(f'已有逐项结果：{completed}/{len(plan["cases"])}；程序通过：{passed}（非独立语义接受结论）')
    if not summary or not summary.get('full_split_success_rate_available'):print('整轮尚未完成，暂无完整九项成功率。')
    if pause:print('暂停原因：'+str(pause.get('reason')))
    if exit_record:print('执行器退出码：'+str(exit_record.get('returncode')))
    print('\n'.join(live_details))
    print('逐项结算日志：'+str(directory/'execution.log'))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--directory',type=Path,default=DEFAULT);args=parser.parse_args();main(args.directory.resolve())
