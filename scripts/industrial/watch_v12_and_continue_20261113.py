"""Observe this new suite once; never replay it; gate all later work on actual evidence."""
import json,os,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];ART=ROOT/'artifacts/industrial';APP='/opt/industrial-envs/env-app/bin/python'
out=ART/'v12_execution_followthrough_20261113';out.mkdir(exist_ok=False)
env={**os.environ,'PYTHONPATH':str(ROOT/'src')}
def event(kind,**kw):
 with (out/'events.jsonl').open('a') as f:
  f.write(json.dumps({'at_unix':time.time(),'kind':kind,**kw})+'\n');f.flush();os.fsync(f.fileno())
def run(name,*args):
 event(name,status='started')
 with (out/(name+'.log')).open('x') as f:subprocess.run([APP,*map(str,args)],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
 event(name,status='completed')
try:
 event('waiting_for_actual_results')
 deadline=time.monotonic()+8*3600
 raw=ART/'common_budget_calibration_v12_20261113/budget_report.json';xml=ART/'protocol_revision_v11_20261113/regression_after_reconciliation.xml'
 while not (raw.exists() and xml.exists()):
  assert time.monotonic()<deadline,'wait deadline reached'
  time.sleep(10)
 run('register_regression',ROOT/'scripts/industrial/register_current_regression_20261113.py','--xml',xml,'--log',xml.with_name('regression_after_reconciliation.log'),'--output',ART/'current_protocol_regression_v9_20261113')
 run('capacity_review',ROOT/'scripts/industrial/review_4b_budget_capacity_v5_20261113.py','review')
 capacity=ART/'common_budget_calibration_v12_20261113/capacity_report.json'
 assert json.loads(capacity.read_text())['status']=='accepted','capacity gate rejected; no baseline or training'
 run('formal_continuation',ROOT/'scripts/industrial/continue_4b_formal_pipeline_v8_20261113.py','--output',ART/'qwen3_4b_formal_continuation_v8_20261113')
 event('finished',status='complete')
except Exception as e:
 event('stopped',status='failed_closed',error_kind=type(e).__name__,message=str(e));raise
