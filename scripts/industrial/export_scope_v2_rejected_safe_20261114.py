"""Versioned export with source-backed public control lineage checks.

Scripted reachability traces and rejected coordinator actions are never labels.
Hard business success and syntax checks do not imply semantic acceptance.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from audit_teacher_data import trace_samples
from audit_public_input_scope_v2_20261114 import lineage_records, public_input_issues
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def export(pilot,out,*,allowed_task_ids=None):
    assert not out.exists();protocol=json.loads((pilot/'protocol.json').read_text())
    assert sha(pilot/'selection.json')==protocol['selection_sha256']
    # Use immutable bundle, not an assumption that later live code is identical.
    for name,h in protocol['files'].items():assert sha(pilot/'source_bundle'/Path(name).relative_to(ROOT))==h,name
    out.mkdir(parents=True);samples=[];index=[];seen=set();episodes=[];held=[]
    for c in protocol['cases']:
        case=pilot/c['directory'];plan=json.loads((case/'plan.json').read_text());assert sha(case/'plan.json')==c['plan_sha256']
        if allowed_task_ids is not None and plan['public']['task_id'] not in allowed_task_ids:
            held.append({'case':case.name,'task_id':plan['public']['task_id'],'reason':'quarantined_engineering_only'});continue
        if not (case/'verdict.json').exists():held.append({'case':case.name,'reason':'not_finished'});continue
        verdict=json.loads((case/'verdict.json').read_text());summary=verdict['summary']
        if not verdict['score']['success'] or summary.get('error') or summary.get('provider_failures') or summary.get('inflight') or (summary.get('budget') or {}).get('unknown_usage_calls'):
            held.append({'case':case.name,'reason':'task_hard_or_provider_failure','verdict_sha256':sha(case/'verdict.json')});continue
        assert plan['private']['split']=='train'
        checkpoint=case/'checkpoint';manifest=json.loads((checkpoint/'manifest.json').read_text())
        for name,h in manifest['files'].items():assert sha(checkpoint/name)==h,name
        assert manifest['run_id']==plan['run_id']
        trace_path=checkpoint/'trace.jsonl';trace=list(map(json.loads,trace_path.read_text().splitlines()));provenance=trace_samples(trace)
        api_requests=[]
        for p in checkpoint.glob('*.api.jsonl'):
            for x in map(json.loads,p.read_text().splitlines()):
                if x.get('kind')=='request':api_requests.append(x['reservation_id'])
        assert api_requests,'Scripted runs are not teacher examples'
        cfg=json.loads((case/'pilot_control.json').read_text())
        with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
            for rid in api_requests:
                row=db.execute('select actual,status from reservations where id=?',(rid,)).fetchone()
                assert row and type(row[0]) is int and row[1]=='http_200',(rid,row)
        decisions=[];pending=None; public_history=lineage_records(checkpoint)
        for i,t in enumerate(trace):
            if t['kind']=='coordinator_input':pending={'input':t,'input_index':i}
            elif t['kind']=='coordinator_output' and pending:
                try:pending['action']=Action.model_validate(parse_json(t['message'].get('content'))).model_dump()
                except (ValueError,TypeError):pending=None
            elif t['kind']=='action_rejected':pending=None
            elif t['kind']=='action_result' and pending and 'action' in pending:
                a=pending['action'];messages=pending['input']['messages'];state=json.loads(messages[-1]['content'])
                assert a['task_id']==state['task_id']=='task'
                assert a['state_version']==state['state_version']==pending['input']['context_state_version']
                assert not public_input_issues(messages, records=public_history, state_version=a['state_version'])
                def check_private(v):
                    if isinstance(v,dict):
                        assert not {'recovery_profile','reachability_recipe','expected_recovery_private'}&v.keys()
                        for x in v.values():check_private(x)
                    elif isinstance(v,list):
                        for x in v:check_private(x)
                check_private(state)
                binding=validate_delegation(state,Action.model_validate(a)) if a['action']=='delegate_workorder' else None
                completion=json.dumps(a,ensure_ascii=False,separators=(',',':'))
                identity=hashlib.sha256(json.dumps([messages,completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                assert provenance[identity]=={'input_index':pending['input_index'],'result_index':i,'context_state_version':a['state_version']}
                record={'messages':messages,'completion':completion,'split':'train','episode_id':plan['run_id'],'group':plan['private']['group'],'teacher_model':plan['models']['coordinator'],'source_trace':str(trace_path.resolve()),'source_state_version':a['state_version'],'sample_hash':identity}
                decision={'input':pending['input'],'action':a,'input_line_1based':pending['input_index']+1,'result_line_1based':i+1,'sample_hash':identity,'typed_binding':binding,'semantic_review':'pending'}
                decisions.append(decision)
                if identity not in seen:
                    seen.add(identity);samples.append(record);index.append({'row_1based':len(samples),'sample_hash':identity,'task_id':plan['public']['task_id'],'source_trace':str(trace_path.resolve()),'source_trace_sha256':sha(trace_path),'input_line_1based':pending['input_index']+1,'result_line_1based':i+1,'migration':'none_actual_new_teacher_input_and_output','case_plan_sha256':sha(case/'plan.json'),'checkpoint_manifest_sha256':sha(checkpoint/'manifest.json'),'verdict_sha256':sha(case/'verdict.json')})
                pending=None
        packet=out/case.name;packet.mkdir();write(packet/'decisions.json',decisions)
        write(packet/'manifest.json',{'run_id':plan['run_id'],'task_id':plan['public']['task_id'],'group':plan['private']['group'],'models':plan['models'],'source_trace':str(trace_path.resolve()),'source_trace_sha256':sha(trace_path),'case_plan':str((case/'plan.json').resolve()),'case_plan_sha256':sha(case/'plan.json'),'decision_count':len(decisions),'checkpoint_verified':True,'recoverable_rejections':verdict['rejections'],'accepted_for_training':False})
        episodes.append({'case':case.name,'task_id':plan['public']['task_id'],'run_id':plan['run_id'],'group':plan['private']['group'],'decisions':len(decisions),'packet_sha256':sha(packet/'decisions.json'),'manifest_sha256':sha(packet/'manifest.json')})
    (out/'train_candidate.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in samples))
    (out/'evidence_index.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in index))
    report={'status':'pending_independent_semantic_review_not_accepted','source_protocol':str((pilot/'protocol.json').resolve()),'source_protocol_sha256':sha(pilot/'protocol.json'),'episodes':episodes,'held_cases':held,'rows':len(samples),'groups':dict(Counter(r['group'] for r in samples)),'actions':dict(Counter(json.loads(r['completion'])['action'] for r in samples)),'data_sha256':sha(out/'train_candidate.jsonl'),'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'accepted_for_training':False,'scripted_traces_included':False,'rejected_coordinator_actions_included':False,'original_1190_modified':False,'official_final_file_audit_required':True}
    write(out/'manifest.json',report);print(json.dumps({'rows':len(samples),'episodes':len(episodes),'held_cases':len(held),'accepted_for_training':False}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('pilot',type=Path);p.add_argument('output',type=Path);a=p.parse_args();export(a.pilot.resolve(),a.output.resolve())
