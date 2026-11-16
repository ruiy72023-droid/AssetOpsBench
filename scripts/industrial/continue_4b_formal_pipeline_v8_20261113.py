"""Evidence-gated base dev, original-base SFT, backup, dev selection and test.

No missing acceptance is inferred. No per-task budget extension, provider retry,
diagnostic initialization or automatic spending-limit increase is supported.
"""
import argparse,json,os,socket,subprocess,time,urllib.request
from pathlib import Path
from local_4b_identity import ROOT,MODEL,sha

ART=ROOT/'artifacts/industrial'
APP='/opt/industrial-envs/env-app/bin/python'
VERL='/opt/industrial-envs/env-verl/bin/python'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(ART/'qwen3_4b_formal_continuation_20261113'));args=parser.parse_args()
    out=Path(args.output).resolve();assert out.is_relative_to(ART);out.mkdir(parents=True,exist_ok=False)
    budget=ART/'common_budget_calibration_v12_20261113/capacity_report.json'
    technical=ART/'qwen3_4b_reserve4096_acceptance_20261113/result.json'
    scripts=['continue_4b_formal_pipeline_v8_20261113.py','freeze_4b_formal_experiment_20261113.py',
             'run_4b_current_dev_20261113.py','serve_local_coordinator.py','local_4b_identity.py',
             'run_verl_4b_formal.py','verl_4b_formal_entry.py','export_4b_lora_20261113.py',
             'backup_4b_formal_checkpoints_20261113.py','select_4b_sft_checkpoint_20261113.py','review_4b_budget_capacity_v5_20261113.py','freeze_4b_retrieval_inputs_20261113.py']
    frozen={str(ROOT/'scripts/industrial'/s):sha(ROOT/'scripts/industrial'/s) for s in scripts}
    (out/'plan.json').write_text(json.dumps({'status':'frozen_before_continuation','source_files':frozen,
        'budget_report':str(budget),'technical_report':str(technical),'initialization':'original pinned Qwen3-4B only',
        'per_task_budget_changes':False,'automatic_spending_limit_changes':False,'test_requires_method_freeze':True},indent=2)+'\n')
    env={**os.environ,'PYTHONPATH':str(ROOT/'src')};server=None;stage='waiting_for_acceptance'
    def event(stage,**fields):
        with (out/'events.jsonl').open('a') as f:
            f.write(json.dumps({'time_unix':time.time(),'stage':stage,**fields})+'\n');f.flush();os.fsync(f.fileno())
    def run(name,python,script,*args):
        for f,h in frozen.items():assert sha(f)==h,f
        command=[python,str(ROOT/'scripts/industrial'/script),*map(str,args)];event(name,status='started',command=command)
        with (out/(name+'.log')).open('x') as stream:subprocess.run(command,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,check=True)
        event(name,status='completed')
    def start_server(name,adapter=None):
        nonlocal server
        with socket.socket() as probe:probe.bind(('127.0.0.1',18081))
        command=[VERL,str(ROOT/'scripts/industrial/serve_local_coordinator.py'),'--model',str(MODEL),
            '--context','49152','--context-profile',str(ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'),
            '--attention','flash_attention_2','--audit',str(out/(name+'_server_audit.jsonl'))]
        if adapter:command+=['--adapter',str(adapter)]
        stream=(out/(name+'_server.log')).open('x')
        server=subprocess.Popen(command,cwd=ROOT,env={**env,'CUDA_VISIBLE_DEVICES':'1'},stdout=stream,stderr=subprocess.STDOUT);stream.close()
        event(name,status='server_started',pid=server.pid,command=command)
        deadline=time.monotonic()+600
        while True:
            assert server.poll() is None,'owned local server exited before readiness'
            try:
                with urllib.request.urlopen('http://127.0.0.1:18081/health',timeout=2) as response:health=json.load(response)
                if health.get('ready'):break
            except OSError:pass
            assert time.monotonic()<deadline,'local model load deadline reached'
            time.sleep(5)
    def stop_server():
        nonlocal server
        if server is not None:
            server.terminate()
            try:server.wait(timeout=60)
            except subprocess.TimeoutExpired:server.kill();server.wait()
            server=None
    def evaluate(name,adapter=None,split='dev',selection=None):
        directory=ART/name
        args=['prepare',directory,'--budget-report',budget,'--split',split,'--context-profile',ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json']
        if adapter:args+=['--adapter',adapter]
        if selection:args+=['--selection-manifest',selection]
        run(name+'_prepare',APP,'run_4b_current_dev_20261113.py',*args)
        start_server(name,adapter)
        try:run(name+'_execute',APP,'run_4b_current_dev_20261113.py','execute',directory)
        finally:stop_server()
        summary=json.loads((directory/'summary.json').read_text())
        assert summary['status']==f'completed_original_{split}42','evaluation stopped; preserve evidence and review before further requests'
        return directory/'summary.json'
    try:
        event(stage,status='waiting');deadline=time.monotonic()+8*3600
        while not (budget.exists() and technical.exists()):
            if budget.exists():assert json.loads(budget.read_text())['status']=='accepted','common budget not accepted; no base/SFT requests permitted'
            assert time.monotonic()<deadline,'acceptance evidence deadline reached';time.sleep(15)
        assert json.loads(budget.read_text())['status']=='accepted'
        assert json.loads(technical.read_text())['status']=='passed_reserve4096_with_unchanged_training_math'
        stage='base_dev';base=evaluate('qwen3_4b_base_current_dev_20261113')
        stage='formal_entry_and_activation'
        experiment=ART/'qwen3_4b_formal_experiment_20261113'
        run(stage,APP,'freeze_4b_formal_experiment_20261113.py','--output',experiment,'--budget-report',budget,'--base-dev',base,
            '--regression-report',ART/'current_protocol_regression_v9_20261113/report.json',
            '--context-profile',ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json',
            '--official-audit',ART/'final_candidate_4096_audit_20261113/official_verl_audit.json',
            '--data-card',ART/'final_candidate_v2_20261113/data_card_reserve4096.json',
            '--full-output',ART/'qwen3_4b_adapter_full_output4096_20261113/result.json','--reserve-acceptance',technical,'--activate')
        assert json.loads((experiment/'formal_entry_check.json').read_text())['status']=='passed_actual_formal_entry'
        backup=ART/'qwen3_4b_formal_checkpoints_20261113';stream=(out/'formal_backup.log').open('x')
        backup_process=subprocess.Popen([APP,str(ROOT/'scripts/industrial/backup_4b_formal_checkpoints_20261113.py'),'--output',str(backup)],cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT);stream.close();event('formal_backup',status='started',pid=backup_process.pid)
        stage='formal_sft_from_original_base'
        local=Path('/opt/industrial-training/qwen3_4b_formal_sft_20261113')
        run(stage,VERL,'run_verl_4b_formal.py','--data',ART/'final_candidate_v2_20261113/train.jsonl','--card',ART/'final_candidate_v2_20261113/data_card_reserve4096.json',
            '--output',local,'--context','49152','--context-profile',ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json',
            '--config-name','verl_4b_formal_numeric_unaccepted_20261113','--seed','73','--no-drop-loader')
        stage='verify_formal_backups';event(stage,status='waiting')
        assert backup_process.wait(timeout=3600)==0,'complete persistent formal checkpoint verification failed'
        assert json.loads((backup/'result.json').read_text())['status']=='verified_all_formal_checkpoints'
        dev=[]
        for step in [595,1190]:
            stage=f'export_formal_{step}';export=ART/f'qwen3_4b_sft_step{step}_20261113'
            run(stage,VERL,'export_4b_lora_20261113.py','--checkpoint',local/f'checkpoints/global_step_{step}',
                '--config',ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml','--output',export)
            adapter=json.loads((export/'export_report.json').read_text())['adapter']
            stage=f'dev_formal_{step}';dev.append(evaluate(f'qwen3_4b_sft_step{step}_dev_20261113',adapter))
        stage='freeze_checkpoint_selection';selection=ART/'qwen3_4b_sft_selection_20261113.json'
        run(stage,APP,'select_4b_sft_checkpoint_20261113.py','--dev',dev[0],'--dev',dev[1],'--output',selection)
        method=json.loads(selection.read_text());stage='selected_sft_test'
        test=evaluate('qwen3_4b_selected_sft_test_20261113',method['selected']['adapter'],split='test',selection=selection)
        result={'status':'completed_sft_dev_selection_and_selected_test','base_dev':str(base),'dev':[str(d) for d in dev],
            'selection':str(selection),'test':str(test),'formal_backups':str(backup/'result.json'),
            'later_stages_not_started':['4B GRPO technical acceptance and training','P14 controls and ablations','P15 simulation demonstrations']}
        (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');event('pipeline',status=result['status'])
    except BaseException as error:
        event(stage,status='failed_closed',error_kind=type(error).__name__,reason=str(error)[:1000]);raise
    finally:stop_server()

if __name__=='__main__':main()
