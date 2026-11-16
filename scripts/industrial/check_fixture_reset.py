"""Reset/replay all 30 in new registered sandboxes, never existing API runs.

This verifies environment resets, not all task policies/end states.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.environment.scenarios import Scenario
from industrial_agent.state.store import digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);args=p.parse_args()
    output=Path(args.output)
    if output.exists():raise ValueError('immutable report already exists')
    fixture=Path(__file__).resolve().parents[2]/'data/industrial/scenarios/private.jsonl'
    results=[];batch=uuid.uuid4().hex[:8]
    for i,line in enumerate(fixture.read_text().splitlines()):
        scenario=Scenario.model_validate_json(line)
        env=RunEnvironment(f'env_reset_{batch}_{i}')
        store,sim=env.initialize(scenario.environment_spec())
        initial=sim.public_state('SIM_CHILLER_01')
        rng=(env.root/'rng.json').read_bytes()
        sim.advance('SIM_CHILLER_01',ticks=3,event_id='same_tick')
        advanced=sim.public_state('SIM_CHILLER_01')
        store.create_task('task','SIM_CHILLER_01',[])
        (env.root/'feedback'/'old.json').write_text('{}')
        store.close();sim.close()
        env.reset(confirm_run_id=env.run_id,reset_id='acceptance_reset')
        store,sim=env.open()
        assert sim.public_state('SIM_CHILLER_01')==initial
        assert rng==(env.root/'rng.json').read_bytes()
        assert store.connection.execute('select count(*) from task_snapshots').fetchone()[0]==0
        assert not list((env.root/'feedback').iterdir())
        sim.advance('SIM_CHILLER_01',ticks=3,event_id='same_tick')
        assert sim.public_state('SIM_CHILLER_01')==advanced
        assert store.connection.execute('select count(*) from outbox').fetchone()[0]==0
        results.append({'fixture':scenario.task_id,'run_id':env.run_id,'initial_hash':digest(initial),'advanced_hash':digest(advanced),'passed':True})
        store.close();sim.close()
    report={'fixtures_sha256':hashlib.sha256(fixture.read_bytes()).hexdigest(),'results':results,'all_passed':True,
        'scope':'30 resets and deterministic telemetry replay; not 30 end-to-end policy acceptance'}
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:json.dump(report,stream,indent=2)
    print(json.dumps({'fixtures':len(results),'all_passed':True,'output':str(output)}))


if __name__=='__main__':main()
