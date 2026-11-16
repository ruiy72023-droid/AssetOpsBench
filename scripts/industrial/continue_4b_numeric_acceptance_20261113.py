"""Finish only technical acceptance after the running 49K probe succeeds.

No formal activation, teacher requests, or training initialization occurs here.
Every child failure stops the sequence and is recorded; no automatic retries.
"""
import json,os,subprocess,sys,time
from pathlib import Path
from local_4b_identity import ROOT,sha

LOCAL=Path('/opt/industrial-training')
ART=ROOT/'artifacts/industrial'
LONG=LOCAL/'qwen3_4b_numeric_stability_20261113'
STATE=ART/'qwen3_4b_numeric_acceptance_pipeline_20261113'

def main():
    STATE.mkdir(parents=True,exist_ok=False)
    names=['audit_4b_tail_training_resume_20261113.py','persist_4b_diagnostic_20261113.py',
           'export_4b_lora_20261113.py','audit_4b_adapter_full_output_20261113.py',
           'local_4b_identity.py',Path(__file__).name]
    frozen={str(ROOT/'scripts/industrial'/n):sha(ROOT/'scripts/industrial'/n) for n in names}
    (STATE/'plan.json').write_text(json.dumps({'status':'frozen_before_continuation','source_files':frozen,
        'requires_passed_49k_report':str(LONG/'result.json'),'formal_activation':False,
        'diagnostic_checkpoints_must_not_initialize_sft':True},indent=2)+'\n')
    events=STATE/'events.jsonl'
    def event(stage,status,**fields):
        with events.open('a') as f:
            f.write(json.dumps({'time_unix':time.time(),'stage':stage,'status':status,**fields})+'\n');f.flush();os.fsync(f.fileno())
    def run(stage,script,*args,gpu=None):
        for f,h in frozen.items():assert sha(f)==h,f
        command=[sys.executable,str(ROOT/'scripts/industrial'/script),*map(str,args)]
        event(stage,'started',command=command)
        env={**os.environ,'PYTHONPATH':str(ROOT/'src'),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2'}
        if gpu is not None:env['CUDA_VISIBLE_DEVICES']=gpu
        with (STATE/(stage+'.log')).open('x') as log:subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        event(stage,'completed')
    stage='wait_for_49k'
    try:
        event(stage,'waiting');deadline=time.monotonic()+3*3600
        while not (LONG/'result.json').exists():
            assert time.monotonic()<deadline,'49K result did not appear within three hours'
            time.sleep(15)
        report=json.loads((LONG/'result.json').read_text());assert report['status']=='passed' and report['new_process_resume_exact']
        event(stage,'passed',result_sha256=sha(LONG/'result.json'))
        stage='actual_4b_tail'
        tail=LOCAL/'qwen3_4b_numeric_tail_20261113'
        run(stage,'audit_4b_tail_training_resume_20261113.py','--selection-plan',LOCAL/'qwen3_4b_distributed_parity_20261113/plan.json',
            '--data',ART/'final_candidate_v2_20261113/train.jsonl','--output',tail,'--numeric-profile')
        assert json.loads((tail/'result.json').read_text())['status']=='passed'
        stage='export_actual_long_adapter'
        export=ART/'qwen3_4b_numeric_adapter_export_20261113'
        run(stage,'export_4b_lora_20261113.py','--checkpoint',LONG/'continuous/checkpoints/global_step_21',
            '--config',ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml','--output',export,'--diagnostic')
        exported=json.loads((export/'export_report.json').read_text());assert exported['status']=='passed'
        stage='actual_lora_full_output'
        run(stage,'audit_4b_adapter_full_output_20261113.py','--output',ART/'qwen3_4b_adapter_full_output_20261113',
            '--data',ART/'final_candidate_v2_20261113/train.jsonl','--profile',ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json',
            '--adapter',exported['adapter'],gpu='1')
        for source in [LONG,tail]:
            stage='persist_'+source.name
            run(stage,'persist_4b_diagnostic_20261113.py','--source',source,'--output',ART/source.name,'--include-checkpoints')
        result={'status':'passed_all_technical_continuations','formal_training_started':False,'formal_configuration_activated':False,
                'evidence':[str(ART/LONG.name/'result.json'),str(ART/tail.name/'result.json'),str(ART/'qwen3_4b_adapter_full_output_20261113/result.json')]}
        (STATE/'result.json').write_text(json.dumps(result,indent=2)+'\n');event('pipeline','completed')
    except BaseException as error:
        event(stage,'failed',error_kind=type(error).__name__,reason=str(error)[:1000]);raise

if __name__=='__main__':main()
