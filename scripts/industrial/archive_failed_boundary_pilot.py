"""Checkpoint a stopped, settled failed pilot without resetting its history."""
import argparse,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.state.store import Store
from checkpoint_episode import save_episode_checkpoint

def main():
 p=argparse.ArgumentParser();p.add_argument('directory');a=p.parse_args();directory=Path(a.directory).resolve()
 plan=json.loads((directory/'plan.json').read_text());summary=json.loads((directory/'summary.json').read_text());cfg=json.loads((directory/'pilot_control.json').read_text())
 if not summary['error'] or summary['inflight'] or summary['checkpoint_saved']:raise ValueError('not a stopped failed pilot')
 with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
  if db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]:raise ValueError('inflight requests')
 env=RunEnvironment(plan['run_id'])
 with env.session():
  store=Store(env.root/'state.sqlite',ephemeral=True)
  try:
   s=store.load_task('task')
   if s['lifecycle']=='RUNNING':store.update_task('task',s['state_version'],event_id='archive_failed_pilot_'+plan['run_id'],event_kind='operator_archive_failed_diagnostic',lifecycle='FAILED_BLOCKED',outcome={'reason':summary['error'],'original_summary_preserved':True,'no_retry':True})
   elif s['lifecycle']!='FAILED_BLOCKED':raise ValueError('unexpected lifecycle')
  finally:store.close()
 result=save_episode_checkpoint(plan['run_id'],directory/'failed_checkpoint')
 print(json.dumps({'run_id':plan['run_id'],'checkpoint':result['lifecycle'],'summary_unchanged':True}))
if __name__=='__main__':main()
