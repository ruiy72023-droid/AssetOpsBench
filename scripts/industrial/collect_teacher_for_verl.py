"""Continue frozen teacher collection during verl migration, without training."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from frozen_resume import prepare

ROOT=Path(__file__).resolve().parents[2]
APP='/opt/industrial-envs/env-app/bin/python'
from industrial_agent.api_config import MODELS


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--pilot',required=True);parser.add_argument('--pilot-pid',required=True,type=int);parser.add_argument('--output',required=True);args=parser.parse_args()
    pilot=Path(args.pilot).resolve();out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
    def event(kind,**fields):
        row={'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'kind':kind,**fields}
        with (out/'events.jsonl').open('a') as log:log.write(json.dumps(row,ensure_ascii=False)+'\n');log.flush();os.fsync(log.fileno())
        print(json.dumps(row,ensure_ascii=False),flush=True)
    try:
        event('waiting_for_existing_pilot',pilot=str(pilot),pid=args.pilot_pid,training_framework='verl',training_launched=False)
        while not (pilot/'summary.json').exists():
            proc=Path('/proc')/str(args.pilot_pid)
            if not proc.exists() or (proc/'stat').read_text().split()[2]=='Z':raise RuntimeError('pilot stopped before summary; resume its exact frozen runner, without resetting old databases')
            time.sleep(2)
        summary=json.loads((pilot/'summary.json').read_text())
        if summary['infrastructure_errors']:raise RuntimeError('pilot has infrastructure errors; inspect retained failures before expansion')
        source,driver=prepare(pilot,'/opt/industrial-pipeline/frozen_teacher_for_verl')
        command=[APP,str(driver),'--dataset','data/industrial/benchmark_v3','--release','release_v3_4.json','--split','train','--coordinator',MODELS['teacher'],'--workers','6','--output',str(out/'episodes'),'--reuse-episodes',str(pilot/'episodes.json')]
        env={**os.environ,'PYTHONPATH':str(source/'src')+':'+str(source/'scripts/industrial'),'OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','TOKENIZERS_PARALLELISM':'false'}
        for name,cmd in [('teacher_collection',command),('export_sft',[APP,str(source/'scripts/industrial/export_sft.py'),'--episodes',str(out/'episodes/episodes.json'),'--output',str(out/'sft_data')])]:
            event('stage_started',stage=name,command=cmd,source=str(source))
            with (out/(name+'.log')).open('a') as log:result=subprocess.run(cmd,cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT)
            event('stage_finished',stage=name,returncode=result.returncode)
            if result.returncode:raise RuntimeError(name+' failed; see retained log')
        card=json.loads((out/'sft_data/data_card.json').read_text())
        event('collection_finished',data_status=card['status'],verified_episodes=card['verified_episode_count'],missing_groups=card['missing_groups'],training_launched=False,framework='verl')
        if card['status']!='accepted_for_sft':raise RuntimeError('formal data quality gate not passed; do not start industrial SFT')
    except Exception as error:
        event('collection_gate_failed',error_kind=type(error).__name__,reason=str(error));raise


if __name__=='__main__':main()
