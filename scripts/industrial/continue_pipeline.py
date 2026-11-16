"""Authorized staged execution with real gates, checkpoints and resumable logs.

Never marks a missing model/data/performance result complete. A failed gate
writes its exact reason and a partial report; no synthetic training fallback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.audit import ROOT,save,stamp
from industrial_agent.benchmark import paired_group_bootstrap
from industrial_agent.training.provenance import policy_version

APP='/opt/industrial-envs/env-app/bin/python'
TRAIN='/opt/industrial-envs/env-train/bin/python'


def main():
    selection=ROOT/'configs/industrial/training_backend.json'
    if selection.exists():
        choice=json.loads(selection.read_text())
        if not choice.get('formal_custom_training_enabled',choice.get('selected_framework')!='verl'):
            raise SystemExit('Custom training is disabled in the selected project configuration.')
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--config',default='configs/industrial/continuation_pipeline.json');p.add_argument('--resume',action='store_true');p.add_argument('--base-server-pid',type=int);p.add_argument('--shared-teacher-episodes',help='Reuse the accepted common teacher collection instead of collecting a second copy.');args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=args.resume)
    config=json.loads((ROOT/args.config).read_text());active={'child':None};owned_server=None
    local=Path('/opt/industrial-training')/out.name;local.mkdir(parents=True,exist_ok=True)
    def record(kind,**data):
        entry={'at':stamp(),'kind':kind,**data}
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(entry,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        print(json.dumps(entry,ensure_ascii=False),flush=True)
        with (ROOT/'docs/PROGRESS.md').open('a') as f:f.write('\n### 自动接续 '+entry['at']+'\n\n'+json.dumps(entry,ensure_ascii=False)+'\n')
    def interrupt(sig,frame):
        child=active['child']
        if child and child.poll() is None:os.killpg(child.pid,signal.SIGTERM)
        record('operator_interrupted',signal=sig,old_databases_and_budgets_preserved=True)
        raise SystemExit(130)
    signal.signal(signal.SIGTERM,interrupt);signal.signal(signal.SIGINT,interrupt)
    def copy_tree_verified(source,destination):
        source=Path(source);destination=Path(destination)
        manifest=destination.parent/(destination.name+'.sha256.json')
        if manifest.exists():return
        if not destination.exists():subprocess.run(['cp','-a','--',str(source),str(destination)],check=True)
        hashes={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*') if p.is_file()}
        if any(hashlib.sha256((destination/n).read_bytes()).hexdigest()!=h for n,h in hashes.items()):raise ValueError('checkpoint terminal-copy readback failed')
        save(manifest,hashes)
    def run(name,cmd,*,resume_flag=False,watch=None,pause_at_checkpoint=False):
        done=out/(name+'.done.json')
        if done.exists():return json.loads(done.read_text())
        frozen_root=None
        if resume_flag and '--output' in cmd and Path(cmd[cmd.index('--output')+1]).exists():
            batch=Path(cmd[cmd.index('--output')+1]);cmd=cmd+['--resume']
            if (batch/'protocol.json').exists() and Path(cmd[1]).name=='run_benchmark.py':
                from frozen_resume import prepare
                frozen_root,driver=prepare(batch,local/'frozen_sources');cmd=[cmd[0],str(driver),*cmd[2:]]
        record('stage_started',stage=name,command=cmd,cwd=str(ROOT))
        env={**os.environ,'PYTHONPATH':str(ROOT/'src'),'OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','TOKENIZERS_PARALLELISM':'false'}
        if frozen_root:env['PYTHONPATH']=str(frozen_root/'src')+':'+str(frozen_root/'scripts/industrial')
        with (out/(name+'.log')).open('a') as log:
            child=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True);active['child']=child;paused=None
            while child.poll() is None:
                if watch:
                    trace=Path(watch)/'training.jsonl'
                    if trace.exists():
                        for line in trace.read_text().splitlines():
                            try:event=json.loads(line)
                            except ValueError:continue
                            if event.get('kind')=='checkpoint':
                                source=Path(event['path']);destination=out/'training_checkpoints'/source.name;destination.parent.mkdir(exist_ok=True)
                                copy_tree_verified(source,destination)
                                if pause_at_checkpoint and event['step']>=20:
                                    paused=str(source);os.killpg(child.pid,signal.SIGTERM);break
                if paused:break
                time.sleep(2)
            code=child.wait();active['child']=None
        result={'command':cmd,'returncode':code,'paused_checkpoint':paused}
        if code and not paused:raise RuntimeError('stage '+name+' failed; see '+str(out/(name+'.log')))
        save(done,result);record('stage_finished',stage=name,**result);return result
    def benchmark(name,split,*,teacher=False,local_model=None,per_group=None,reuse=None):
        target=out/name
        cmd=[APP,'scripts/industrial/run_benchmark.py','--dataset',config['dataset'],'--release',config['release'],'--split',split,'--coordinator',MODELS['teacher'] if teacher else MODELS['experts'],'--workers',str(config['teacher_workers'] if teacher and not per_group else config['pilot_workers']),'--output',str(target)]
        if per_group:cmd+=['--per-group',str(per_group)]
        if local_model:cmd+=['--local-model',local_model,'--local-url','http://127.0.0.1:18083/v1']
        if reuse:cmd+=['--reuse-episodes',str(reuse)]
        run(name,cmd,resume_flag=True)
        return json.loads((target/'summary.json').read_text())
    def stop_server(pid):
        if not pid:return
        proc=Path('/proc')/str(pid)/'cmdline'
        if proc.exists():
            command=proc.read_bytes().replace(b'\0',b' ').decode()
            if 'scripts/industrial/serve_local_coordinator.py' not in command or '--port 18083' not in command:raise ValueError('refusing to stop unrelated process')
            os.kill(pid,signal.SIGTERM)
            for _ in range(100):
                if not proc.exists():break
                time.sleep(.2)
    def server(adapter=None):
        nonlocal owned_server
        if owned_server:stop_server(owned_server.pid);owned_server.wait();owned_server=None
        model='Qwen3-1.7B'+(':adapter' if adapter else ':base');expected=policy_version(adapter)
        with httpx.Client(trust_env=False,timeout=2) as c:
            try:
                h=c.get('http://127.0.0.1:18083/health').json()
                if h['model']==model and h['policy_version']==expected and h['context']==config['local_context']:return model
                raise RuntimeError('port 18083 has a different model; stop only its recorded owned PID')
            except httpx.RequestError:pass
        path=out/('server_'+expected[:12]+'.log');log=path.open('a')
        cmd=[TRAIN,'-u','scripts/industrial/serve_local_coordinator.py','--port','18083','--context',str(config['local_context']),'--audit',str(out/('server_'+expected[:12]+'.jsonl'))]
        if adapter:cmd+=['--adapter',str(adapter)]
        owned_server=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT);log.close()
        for _ in range(1800):
            if owned_server.poll() is not None:raise RuntimeError('owned inference server exited')
            try:
                with httpx.Client(trust_env=False,timeout=2) as c:h=c.get('http://127.0.0.1:18083/health').json()
                if h['policy_version']!=expected:raise ValueError('policy hash mismatch')
                record('inference_ready',model=model,policy_version=expected,pid=owned_server.pid,context=h['context']);return model
            except httpx.RequestError:time.sleep(.5)
        raise TimeoutError('model server startup timeout')
    def partial_report(status,reason=None):
        report=['# 工业多Agent执行报告','',f'状态：{status}',f'生成时间：{stamp()}','',config['reporting'],'',f'原因：{reason}' if reason else '所有已列阶段的原始工件见本目录；性能只采用实际独立验证结果。','', '该报告不表示真实工厂上线，不声称真实维修根因准确率。']
        (out/'REPORT.md').write_text('\n'.join(report)+'\n')
    try:
        save(out/'launch.json',{'at':stamp(),'pid':os.getpid(),'config':config,'config_sha256':hashlib.sha256((ROOT/args.config).read_bytes()).hexdigest()}) if not (out/'launch.json').exists() else None
        if args.shared_teacher_episodes:
            teacher_episodes=Path(args.shared_teacher_episodes).resolve()
            if not teacher_episodes.is_file():raise RuntimeError('shared teacher collection is not complete; keep this route queued without initializing new databases')
            record('shared_teacher_collection_selected',path=str(teacher_episodes),sha256=hashlib.sha256(teacher_episodes.read_bytes()).hexdigest(),new_teacher_collection=False)
        else:
            pilot=benchmark('teacher_pilot','train',teacher=True,per_group=1)
            if pilot['infrastructure_errors']:raise RuntimeError('teacher pilot has infrastructure/runner failures; inspect all retained failures before expansion')
            teacher=benchmark('teacher_collection','train',teacher=True,reuse=out/'teacher_pilot/episodes.json')
            teacher_episodes=out/'teacher_collection/episodes.json'
        run('sft_export',[APP,'scripts/industrial/export_sft.py','--episodes',str(teacher_episodes),'--output',str(out/'sft_data')])
        card=json.loads((out/'sft_data/data_card.json').read_text())
        if card['status']!='accepted_for_sft':raise RuntimeError('data quality gate: '+json.dumps({k:card[k] for k in ('status','verified_episode_count','coverage','missing_groups')}))
        run('capacity_audit',[TRAIN,'scripts/industrial/measure_sft_context.py','--data',str(out/'sft_data/train.jsonl'),'--output',str(out/'capacity.json'),'--limit',str(config['sft_context'])])
        base_model=server();base=benchmark('base_dev','dev',local_model=base_model,per_group=config['dev_per_group'])
        stop_server(args.base_server_pid)
        if owned_server:stop_server(owned_server.pid);owned_server.wait();owned_server=None
        run('long_context_gpu_probe',[TRAIN,'scripts/industrial/gpu_smoke.py','--model','/opt/industrial-models/Qwen3-1.7B','--output',str(local/'gpu_probe'),'--sequence',str(config['sft_context']),'--steps','20'])
        copy_tree_verified(local/'gpu_probe',out/'gpu_probe')
        train=[TRAIN,'scripts/industrial/train_sft.py','--data',str(out/'sft_data/train.jsonl'),'--card',str(out/'sft_data/data_card.json'),'--output',str(local/'sft'),'--context',str(config['sft_context']),'--epochs',str(config['sft_epochs']),'--seed',str(config['sft_seed']),'--accumulation',str(config['sft_accumulation'])]
        initial=run('sft_resume_probe_start',train,watch=local/'sft',pause_at_checkpoint=True)
        if initial['paused_checkpoint']:run('sft_complete',train+['--resume',initial['paused_checkpoint']],watch=local/'sft')
        checkpoints=sorted((local/'sft').glob('checkpoint_*'))
        candidates=checkpoints[-2:];evaluated=[]
        for checkpoint in candidates:
            model=server(checkpoint/'adapter');name='sft_dev_'+checkpoint.name;result=benchmark(name,'dev',local_model=model,per_group=config['dev_per_group'])
            evaluated.append((result['success_count'],checkpoint,result,name))
        if not evaluated:raise RuntimeError('SFT produced no evaluable checkpoint')
        wins,selected,selected_dev,selected_name=max(evaluated,key=lambda x:(x[0],-x[2]['infrastructure_errors']))
        selection={'selected_adapter':str(selected/'adapter'),'selected_adapter_policy_version':policy_version(selected/'adapter'),'dev_evaluated':True,'sft_improved_or_diagnosed':wins>base['success_count'],'base_dev_success':base['success_count'],'sft_dev_success':wins,'scope':'3 development semantic groups; exploratory'}
        if not (out/'selection.json').exists():save(out/'selection.json',selection)
        if wins<=base['success_count']:raise RuntimeError('SFT did not improve the fixed dev subset; inspect coverage/mask/learning curves before GRPO, not a reason to hide the negative result')
        if owned_server:stop_server(owned_server.pid);owned_server.wait();owned_server=None
        rl_results=[]
        for seed in config['grpo_training_seeds']:
            adapter=selected/'adapter';optimizer=None;parent=None
            for index,task in enumerate(config['grpo_training_tasks']):
                group=out/f'rl_seed_{seed}_group_{index}';cmd=[APP,'scripts/industrial/sample_grpo_group.py','--dataset',config['dataset'],'--task-id',task,'--adapter',str(adapter),'--selection',str(out/'selection.json'),'--output',str(group),'--G',str(config['grpo_G']),'--seed',str(seed+1000*index),'--reward','terminal']
                if parent:cmd+=['--parent-update',str(parent)]
                run(f'rl_rollout_{seed}_{index}',cmd)
                update=local/f'rl_seed_{seed}_group_{index}';cmd=[TRAIN,'scripts/industrial/update_grpo_group.py','--group',str(group/'group.json'),'--adapter',str(adapter),'--output',str(update)]
                if optimizer:cmd+=['--optimizer',str(optimizer)]
                run(f'rl_update_{seed}_{index}',cmd);copy_tree_verified(update,out/update.name)
                adapter=update/'adapter';optimizer=update/'optimizer_rng.pt';parent=update/'update.json'
            result=benchmark(f'rl_dev_{seed}','dev',local_model=server(adapter),per_group=config['dev_per_group']);rl_results.append((result['success_count'],adapter,seed,result))
            if owned_server:stop_server(owned_server.pid);owned_server.wait();owned_server=None
        rl_best=max(rl_results,key=lambda x:x[0]);variants=[('base',None),('sft',selected/'adapter'),('rl',rl_best[1])];test_rows=[]
        for variant,adapter in variants:
            model=server(adapter);benchmark(variant+'_test','test',local_model=model,per_group=config['test_per_group'])
            for row in json.loads((out/(variant+'_test')/'episodes.json').read_text())['episodes']:test_rows.append({**row,'variant':variant})
            if owned_server:stop_server(owned_server.pid);owned_server.wait();owned_server=None
        stats={'sft_vs_base':paired_group_bootstrap(test_rows,'sft','base'),'rl_vs_sft':paired_group_bootstrap(test_rows,'rl','sft'),'training_seeds':config['grpo_training_seeds'],'evaluation_repeats_per_group':config['test_per_group'],'raw_rows':test_rows}
        if not (out/'statistics.json').exists():save(out/'statistics.json',stats)
        best=rl_best[1] if rl_best[0]>wins else selected/'adapter';deployed=server(best)
        if not (out/'deployment.json').exists():save(out/'deployment.json',{'model':deployed,'adapter':str(best),'policy_version':policy_version(best),'selected_on':'development_only','online_training':False,'loopback_url':'http://127.0.0.1:18083/v1'})
        run('demo',[APP,'scripts/industrial/run_benchmark.py','--dataset',config['dataset'],'--release',config['release'],'--split','train','--family','restore,lost_receipt,revision,not_restored,draft','--per-group','1','--workers','3','--local-model',deployed,'--local-url','http://127.0.0.1:18083/v1','--output',str(out/'demo')],resume_flag=True)
        partial_report('已完成本配置的采集/训练/评测链路；查看负结果、统计范围与未覆盖正式消融')
        record('configured_pipeline_complete',report=str(out/'REPORT.md'),not_full_project_acceptance=True)
    except Exception as error:
        partial_report('阶段验收未通过，未伪造后续完成',str(error));record('gate_failed',error_kind=type(error).__name__,reason=str(error),report=str(out/'REPORT.md'),next_action='Inspect the saved stage log and resume only after resolving this concrete gate; preserve all used budgets and namespaces.')
        raise

if __name__=='__main__':main()
