"""Wait for frozen V6, fix a verified false positive, test, then run fresh V8."""
import difflib,json,os,subprocess,time
from pathlib import Path
from local_4b_identity import ROOT,sha

ART=ROOT/'artifacts/industrial'

def main():
    out=ART/'waiting_approval_guard_repair_20261113';out.mkdir(parents=True,exist_ok=False)
    source=ROOT/'src/industrial_agent/workorder_delegation.py';before=source.read_text()
    anchor="    normalized=re.sub(r'供(?:用户|协调者|协调器)(?:批准|审批)','external_review',normalized)\n"
    assert before.count(anchor)==1
    after=before.replace(anchor,anchor+"    normalized=re.sub(r'(?:等待|等候|待)(?:用户|协调者|协调器)(?:批准|审批)','external_review',normalized)\n")
    (out/'original_source.py').write_text(before);(out/'candidate_source.py').write_text(after)
    (out/'change.patch').write_text(''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile=str(source),tofile=str(source))))
    files=[Path(__file__),source,ROOT/'tests/industrial/test_workorder_delegation_semantics.py',
           ROOT/'scripts/industrial/run_glm_boundary_budget_pilot_v2_20261113.py',
           ROOT/'scripts/industrial/run_common_budget_calibration_v2_20261113.py',
           ROOT/'configs/industrial/controlled_teacher_calibration_v5_20261113.yaml']
    frozen={str(f):sha(f) for f in files};(out/'plan.json').write_text(json.dumps({'status':'waiting_for_v6_before_mutating_source',
        'frozen_files':frozen,'scope':'Waiting for an external user approval is not asking the expert to approve. Separate imperatives remain rejected.',
        'new_generation':'common_budget_calibration_v8_20261113','all_17_tasks_same_budget':True},indent=2)+'\n')
    def event(stage,**fields):
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps({'stage':stage,'time_unix':time.time(),**fields})+'\n');f.flush();os.fsync(f.fileno())
    stage='wait_v6';event(stage);deadline=time.monotonic()+3*3600
    try:
        old=ART/'common_budget_calibration_v6_20261113/budget_report.json'
        while not old.exists():
            assert time.monotonic()<deadline,'V6 did not finish';time.sleep(15)
        report=json.loads(old.read_text());assert report['completed_cases']==report['fixed_case_count']==17
        for f,h in frozen.items():assert sha(f)==h,f
        stage='apply_verified_guard_fix';source.write_text(after);event(stage,new_source_sha256=sha(source))
        env={**os.environ,'PYTHONPATH':str(ROOT/'src')};python='/opt/industrial-envs/env-app/bin/python'
        stage='full_regression';event(stage)
        xml=out/'regression.xml';log=out/'regression.log'
        with log.open('x') as stream:
            test=subprocess.run([python,'-m','pytest','-q','tests/industrial','--junitxml='+str(xml)],cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
        assert test.returncode in {0,1},'test process infrastructure failure'
        regression=ART/'current_protocol_regression_v4_20261113'
        subprocess.run([python,str(ROOT/'scripts/industrial/register_current_regression_20261113.py'),'--xml',str(xml),'--log',str(log),'--output',str(regression)],cwd=ROOT,env=env,check=True)
        judged=json.loads((regression/'report.json').read_text());assert judged['status']=='passed_current_functionality_with_preserved_historical_protocol_rejections'
        event(stage,status=judged['status'],counts=judged['counts'])
        # A provider/output/accounting failure cannot be cured by this input
        # cap and wording change. Preserve it for review before new requests.
        assert all(not r['summary']['error'] and not r['summary'].get('provider_failures') and not r['summary']['inflight']
                   and not r['summary']['budget'].get('unknown_usage_calls') and not r['length_finishes'] for r in report['results'])
        new=ART/'common_budget_calibration_v8_20261113';runner=ROOT/'scripts/industrial/run_common_budget_calibration_v2_20261113.py'
        stage='prepare_uniform_v8';event(stage)
        subprocess.run([python,str(runner),'prepare',str(new),'--budget-profile',str(ROOT/'configs/industrial/controlled_teacher_calibration_v5_20261113.yaml'),'--bounded-model-recovery'],cwd=ROOT,env=env,check=True)
        stage='execute_uniform_v8';event(stage)
        subprocess.run([python,str(runner),'execute',str(new)],cwd=ROOT,env=env,check=True)
        final=json.loads((new/'budget_report.json').read_text());event(stage,status=final['status'],completed_cases=final['completed_cases'])
        (out/'result.json').write_text(json.dumps({'status':'completed_repair_and_recalibration','budget_status':final['status'],
            'regression_report':str(regression/'report.json'),'budget_report':str(new/'budget_report.json'),
            'formal_configuration_activated':False,'formal_training_started':False},indent=2)+'\n')
    except BaseException as error:
        event(stage,status='failed',error_kind=type(error).__name__,reason=str(error)[:1000]);raise

if __name__=='__main__':main()
