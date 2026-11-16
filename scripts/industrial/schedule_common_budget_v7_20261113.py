"""Start a fresh uniform suite only after the previous suite has finished."""
import json,os,subprocess,sys,time
from pathlib import Path
from local_4b_identity import ROOT,sha

def main():
    old=ROOT/'artifacts/industrial/common_budget_calibration_v6_20261113'
    new=ROOT/'artifacts/industrial/common_budget_calibration_v7_20261113'
    marker=new/'continuation_schedule.json';assert not marker.exists()
    frozen={str(p):sha(p) for p in [Path(__file__),new/'protocol.json',new/'selection.json',old/'protocol.json',old/'case_07/input_limit_failure_analysis.json']}
    marker.write_text(json.dumps({'status':'waiting_for_previous_full_suite','frozen_files':frozen,
        'prior_failures_retained':True,'per_case_budget_changes':False,'formal_activation':False},indent=2)+'\n')
    deadline=time.monotonic()+3*3600
    while not (old/'budget_report.json').exists():
        assert time.monotonic()<deadline,'previous fixed suite did not finish'
        time.sleep(15)
    previous=json.loads((old/'budget_report.json').read_text())
    assert previous['completed_cases']==previous['fixed_case_count']==17,'previous suite stopped early; review its failure first'
    assert all(not r['summary']['error'] and not r['summary'].get('provider_failures') and not r['summary']['inflight']
               and not r['summary']['budget'].get('unknown_usage_calls') and not r['length_finishes'] for r in previous['results']), 'unaddressed provider/financial/output failure'
    for f,h in frozen.items():assert sha(f)==h,f
    command=['/opt/industrial-envs/env-app/bin/python',str(ROOT/'scripts/industrial/run_common_budget_calibration_v2_20261113.py'),'execute',str(new)]
    (new/'scheduled_start.json').write_text(json.dumps({'prior_report_sha256':sha(old/'budget_report.json'),'command':command,
        'reason':'New complete fixed suite under a single uniform 96000-byte request cap; old 64000-byte failures preserved.'},indent=2)+'\n')
    subprocess.run(command,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src')},check=True)

if __name__=='__main__':main()
