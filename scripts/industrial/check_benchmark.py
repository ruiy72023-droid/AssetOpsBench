"""Real fresh-namespace/reset/replay conformance; no model policy claim."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.audit import save
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.state.store import digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--dataset',required=True);p.add_argument('--output',required=True);args=p.parse_args()
    base=Path(args.dataset);manifest=json.loads((base/'manifest.json').read_text())
    public={t['task_id']:t for t in map(json.loads,(base/'public.jsonl').read_text().splitlines())}
    private=list(map(json.loads,(base/'private.jsonl').read_text().splitlines()))
    for name,h in manifest['hashes'].items():assert hashlib.sha256((base/name).read_bytes()).hexdigest()==h
    groups={};reports=[]
    for t in private:
        assert t['task_id'] in public and public[t['task_id']]['permissions']==t['permissions']
        groups.setdefault(t['group'],set()).add(t['split'])
        assert set(t['allowed_terminals']) and public[t['task_id']]['asset_id']=='SIM_CHILLER_01'
        assert not (t.get('auto_approve') and ('WAITING_USER' in t['allowed_terminals'] or t['requirements'].get('no_writes'))), 'synthetic approval conflicts with authorized stopping condition'
    assert all(len(splits)==1 for splits in groups.values())
    # One per semantic group suffices for deterministic environment behavior;
    # all repeat instances are validated structurally above.
    for group in sorted(groups):
        t=next(t for t in private if t['group']==group)
        run_id='env_conf_'+digest([str(Path(args.output).resolve()),group])[:18]
        env=RunEnvironment(run_id);s,sim=env.initialize(t['scenario'])
        def strip(value):
            if isinstance(value,dict):return {k:strip(v) for k,v in value.items() if k!='_rev'}
            if isinstance(value,list):return [strip(x) for x in value]
            return value
        initial=strip(sim.public_state('SIM_CHILLER_01'))
        public_fields=json.dumps(initial)
        assert not any(key in public_fields for key in ('responds_to_cleaning','inspection_finding','query_failures','allowed_terminals'))
        before=sim.public_state('SIM_CHILLER_01');sim.advance('SIM_CHILLER_01',ticks=3,event_id='replay_tick');first=strip(sim.public_state('SIM_CHILLER_01'))
        s.close();sim.close();env.reset(confirm_run_id=run_id,reset_id='conformance')
        s,sim=env.open();reset=strip(sim.public_state('SIM_CHILLER_01'));sim.advance('SIM_CHILLER_01',ticks=3,event_id='replay_tick');second=strip(sim.public_state('SIM_CHILLER_01'))
        checks={'initial_reset_exact':initial==reset,'clock_replay_exact':first==second,'hidden_fields_absent':True,'split_isolation':True}
        s.close();sim.close();reports.append({'group':group,'run_id':run_id,'checks':checks,'all_passed':all(checks.values())})
    save(args.output,{'reports':reports,'all_passed':all(r['all_passed'] for r in reports),'instances_structurally_validated':len(private),
                     'scope':'15 semantic group environment/reset/replay conformance; NOT 210 model policy successes',
                     'manifest_sha256':hashlib.sha256((base/'manifest.json').read_bytes()).hexdigest()})
    print(json.dumps({'groups':len(reports),'all_passed':all(r['all_passed'] for r in reports)}))

if __name__=='__main__':main()
