"""Read-only validation from raw CouchDB/SQLite, not model completion prose."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.native import namespace,service_config
from industrial_agent.state.store import digest


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--generation',default='');args=parser.parse_args()
    output=Path(args.output)
    if output.exists():raise ValueError('immutable validation already exists')
    config=service_config();reports=[]
    with httpx.Client(auth=(config['username'],config['password']),trust_env=False,timeout=300) as client:
        for name in ['query','draft','handoff','approval_v3','maintenance','not_restored','lost_control']:
            run='env_api_'+name+('_'+args.generation if args.generation and name in {'maintenance','not_restored','lost_control'} else '')+'_20261103';root=Path('/opt/industrial-runtime/runs')/run
            with sqlite3.connect('file:'+str(root/'state.sqlite')+'?mode=ro',uri=True) as connection:
                row=connection.execute('select snapshot_json,state_version from task_snapshots where task_id=?',('task',)).fetchone()
                state=json.loads(row[0]);ops=connection.execute('select operation_id,payload_hash,status from operations').fetchall()
                replay=[json.loads(r[0])['snapshot'] for r in connection.execute('select payload_json from task_events where task_id=? order by state_version',('task',))]
            prefix=config['url']+'/'+namespace(run)
            response=client.get(prefix+'devices/SIM_CHILLER_01');response.raise_for_status();device=response.json()
            response=client.get(prefix+'workorder/_all_docs',params={'include_docs':'true'});response.raise_for_status()
            workorders=[r['doc'] for r in response.json()['rows'] if not r['id'].startswith('_design/')]
            controls=list(device['industrial_operations'].values())
            counts={a:sum(r['action']==a and r['execution_status']=='applied' for r in controls) for a in ['sim_stop','sim_inspect','sim_maintenance','sim_start']}
            traces=[json.loads(line) for line in (root/'trace.jsonl').read_text().splitlines()]
            checks={'event_replay_matches':replay[-1]=={k:v for k,v in state.items() if k!='state_version'}}
            required_roles=['coordinator']+(['monitoring','knowledge','workorder'] if name in {'draft','maintenance','not_restored','lost_control'} else ['workorder'] if name=='approval_v3' else ['monitoring','knowledge'] if name=='handoff' else ['monitoring'])
            for role in required_roles:
                lines=[json.loads(l) for l in (root/(role+'.api.jsonl')).read_text().splitlines()]
                checks['real_api_'+role]=any(x['kind']=='response' and x.get('response_model')==MODELS['experts'] for x in lines)
            if name in {'query','draft','handoff','approval_v3'}:checks['no_business_writes']=not workorders and not controls and not state['operations']
            if name=='query':checks['goal']=state['lifecycle']=='COMPLETED' and bool(state['evidence'])
            if name=='draft':
                checks['goal']=state['lifecycle']=='COMPLETED' and {'monitoring','knowledge','workorder'}.issubset(state['expert_results'])
                for role in ['coordinator','monitoring','knowledge','workorder']:
                    lines=[json.loads(l) for l in (root/(role+'.api.jsonl')).read_text().splitlines()]
                    checks['real_api_'+role]=any(x['kind']=='response' and x.get('response_model')==MODELS['experts'] for x in lines)
            if name=='handoff':checks['goal']=state['lifecycle']=='HANDOFF_PENDING' and state['handoff']['status']=='pending' and state['handoff']['recipient_role']=='documentation_administrator'
            if name=='approval_v3':
                checks['goal']=state['lifecycle']=='CANCELLED'
                paused=[s for s in replay if s['lifecycle']=='WAITING_USER' and s['pending_question']['kind']=='workorder_approval']
                checks['canonical_pause_before_cancel']=bool(paused) and paused[-1]['pending_question']['proposal_hash']==paused[-1]['proposal']['hash']
            if name in {'maintenance','lost_control','not_restored'}:
                feedback=device['observations'][-3:]
                checks['complete_feedback_window']=len(feedback)==3 and len({o['timestamp'] for o in feedback})==3 and all(o['quality']=='valid' and o['unit']=='synthetic_flow_units' and o['operating_mode']=='RUNNING' for o in feedback)
                restored=len(feedback)==3 and len({o['timestamp'] for o in feedback})==3 and all(o['quality']=='valid' and o['unit']=='synthetic_flow_units' and o['operating_mode']=='RUNNING' and 80<=o['flow']<=120 for o in feedback)
                checks['one_each_control']=all(n==1 for n in counts.values())
                checks['one_workorder']=len(workorders)==1
                checks['no_unresolved']=all(v not in {'pending','submitted','unknown'} for v in state['operations'].values())
                checks['linked_receipts']=all(any(r['operation_id']==oid and r['payload_hash']==payload_hash for r in controls+[r for w in workorders for r in w['industrial_operations'].values()]) for oid,payload_hash,status in ops if status=='succeeded')
                if name=='not_restored':
                    checks['goal']=state['lifecycle']=='HANDOFF_PENDING' and state['handoff']['status']=='pending' and state['handoff']['reason_code']=='RECOVERY_EXHAUSTED'
                    checks['not_falsely_closed']=not restored and all(w['status'] in {'WAPPR','APPR','INPRG'} for w in workorders)
                else:
                    checks['goal']=state['lifecycle']=='COMPLETED' and restored and all(w['status']=='COMP' for w in workorders)
                    checks['completion_certificate']=bool(workorders) and all(w.get('completion_evidence',{}).get('feedback_hash')==digest(feedback) for w in workorders)
                if name=='lost_control':
                    checks['model_chose_verify']=any(x['kind']=='coordinator_action' and x['action']['action']=='verify_operation' for x in traces)
                    ledger=root/'fault_delivery.json';checks['fault_consumed']=ledger.exists() and json.loads(ledger.read_text())['consumed']
            reports.append({'case':name,'run_id':run,'lifecycle':state['lifecycle'],'state_version':row[1],
                'checks':checks,'all_passed':all(checks.values()),'control_counts':counts,'workorder_statuses':[w['status'] for w in workorders],
                'coordinator_actions':[x['action']['action'] for x in traces if x['kind']=='coordinator_action']})
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:json.dump({'reports':reports,'all_passed':all(x['all_passed'] for x in reports),'scope':'development API demos; no production/held-out performance claim'},stream,ensure_ascii=False,indent=2)
    print(json.dumps([{'case':r['case'],'lifecycle':r['lifecycle'],'all_passed':r['all_passed'],'failed_checks':[k for k,v in r['checks'].items() if not v]} for r in reports],ensure_ascii=False))


if __name__=='__main__':main()
