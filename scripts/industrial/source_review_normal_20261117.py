"""Local-only source export and exact review bodies after the fixed batch closes.

No authorize/execute mode, no credentials, no HTTP transport invocation.
"""
import collections
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'scripts/industrial')]
from audit_teacher_data import hidden_paths
from audit_public_input_scope_v2_20261114 import lineage_records, public_input_issues
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.api_sizing import input_bytes
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import body_for, validate
import run_expansion_campaign_20261116 as campaign
read = campaign.read
OP_ID = campaign.OP_ID
OP = OUT = None
TASKS = []

def configure(directory, operation_id, tasks):
    global OP, OUT, TASKS, OP_ID
    OP = Path(directory)
    OUT = OP / 'post_batch_local_review'
    TASKS = list(tasks)
    OP_ID = operation_id



def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write(p, value):
    with p.open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2); f.write('\n')


def jsonl(p, items):
    with p.open('x') as f:
        for item in items: f.write(json.dumps(item, ensure_ascii=False)+'\n')


def trace_samples(trace):
    """Index exact raw teacher completion text; never add model defaults."""
    pending=None;samples={}
    for i,event in enumerate(trace):
        if event['kind']=='coordinator_input':pending={'input':event,'input_index':i}
        elif event['kind']=='coordinator_output' and pending:
            completion=event['message'].get('content')
            # JSON-only is required; do not strip code fences into a new target.
            action=json.loads(completion);Action.model_validate(action)
            pending['completion']=completion
        elif event['kind']=='action_rejected':pending=None
        elif event['kind']=='action_result' and pending and 'completion' in pending:
            identity=hashlib.sha256(json.dumps([pending['input']['messages'],pending['completion']],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            samples[identity]={'input_index':pending['input_index'],'result_index':i,'context_state_version':pending['input']['context_state_version']};pending=None
    return samples


def prepare():
    assert (OP/'OPERATION_CLOSED.json').exists(), 'Wait for a durably closed batch.'
    assert not OUT.exists(), 'Preserve previous local review packages.'
    manifest = read(OP/'source_manifest.json')
    for p,h in manifest['files'].items(): assert sha(p)==h,p
    report = read(OP/'report.json')
    cfg = read(Path(manifest['cases'][0]['directory'])/'pilot_control.json')
    frozen = {str(OP/'source_manifest.json'):sha(OP/'source_manifest.json'), str(OP/'report.json'):sha(OP/'report.json'),
              str(Path(__file__).resolve()):sha(__file__)}
    samples=[]; index=[]; held=[]; episodes=[]; usage=[]; provenance_audits=[]
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        for row in db.execute('SELECT o.*,r.actual,r.status FROM operation_accounting o JOIN reservations r ON r.id=o.reservation_id WHERE o.operation_id=?',(OP_ID,)):
            usage.append(dict(row))
        inflight=db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]
        for entry in manifest['cases']:
            case=Path(entry['directory']); plan=read(case/'plan.json')
            assert entry['task_id']==plan['public']['task_id'] and plan['public']['task_id'] in TASKS
            assert sha(case/'plan.json')==entry['plan_sha256']
            disposition=next(r for r in report['results'] if r['task_id']==entry['task_id'])
            if disposition['classification']!='hard_pass_pending_review':
                held.append({'task_id':entry['task_id'],'disposition':disposition['classification'],
                    'reason':'whole episode excluded, never exported as partial success','data_accepted':False});continue
            verdict=read(case/'verdict.json'); summary=verdict['summary']
            assert verdict['score']['success'] and not summary.get('error') and not summary.get('provider_failures') and not summary.get('inflight') and not summary['budget'].get('unknown_usage_calls')
            checkpoint=case/'checkpoint'; cm=read(checkpoint/'manifest.json')
            for name,h in cm['files'].items(): assert sha(checkpoint/name)==h,name
            assert cm['run_id']==plan['run_id']
            trace_path=checkpoint/'trace.jsonl'; trace=[json.loads(l) for l in trace_path.read_text().splitlines()]
            trusted=lineage_records(checkpoint); source_samples=trace_samples(trace)
            request_ids=[]
            for path in checkpoint.glob('*.api.jsonl'):
                for event in map(json.loads,path.read_text().splitlines()):
                    if event.get('kind')=='request': request_ids.append(event['reservation_id'])
            assert request_ids and len(request_ids)==len(set(request_ids))
            for rid in request_ids:
                receipt=db.execute('SELECT r.actual,r.status,o.operation_id FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE r.id=?',(rid,)).fetchone()
                assert receipt and type(receipt['actual']) is int and receipt['status']=='http_200' and receipt['operation_id']==OP_ID
            pending=None; first_row=len(samples)
            for line,event in enumerate(trace):
                if event['kind']=='coordinator_input': pending={'event':event,'line':line}
                elif event['kind']=='coordinator_output' and pending:
                    pending['raw_completion']=event['message'].get('content')
                    pending['action']=json.loads(pending['raw_completion']);Action.model_validate(pending['action'])
                elif event['kind']=='action_rejected': pending=None
                elif event['kind']=='action_result' and pending and 'action' in pending:
                    action=pending['action']; messages=pending['event']['messages']; state=json.loads(messages[-1]['content'])
                    assert action['state_version']==state['state_version']==pending['event']['context_state_version']
                    issues=public_input_issues(messages,records=trusted,state_version=action['state_version'])
                    assert not issues,issues
                    def private_issues(v):
                        if isinstance(v,dict):
                            assert not {'recovery_profile','reachability_recipe','expected_recovery_private'}&v.keys()
                            for x in v.values(): private_issues(x)
                        elif isinstance(v,list):
                            for x in v: private_issues(x)
                    private_issues(state)
                    if action['action']=='delegate_workorder': validate_delegation(state,Action.model_validate(action))
                    completion=pending['raw_completion']
                    identity=hashlib.sha256(json.dumps([messages,completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                    assert source_samples[identity]=={'input_index':pending['line'],'result_index':line,'context_state_version':action['state_version']}
                    samples.append({'messages':messages,'completion':completion,'split':'train','episode_id':plan['run_id'],
                        'group':plan['private']['group'],'teacher_model':plan['models']['coordinator'],
                        'source_trace':str(trace_path),'source_state_version':action['state_version'],'sample_hash':identity})
                    index.append({'review_row_0based':len(samples)-1,'task_id':entry['task_id'],'sample_hash':identity,
                        'trace_sha256':sha(trace_path),'source_input_line_1based':pending['line']+1,'source_result_line_1based':line+1,
                        'checkpoint_manifest_sha256':sha(checkpoint/'manifest.json'),'plan_sha256':sha(case/'plan.json')})
                    pending=None
            assert len(samples)>first_row
            assert {row['sample_hash'] for row in samples[first_row:]} == set(source_samples), 'Never export a partial episode'
            episodes.append({'task_id':entry['task_id'],'episode_id':plan['run_id'],'rows_0based':list(range(first_row,len(samples)))})
            provenance_audits.append({'task_id':entry['task_id'],'public_input_lineage_checked':True,'private_answer_fields_absent':True,
                'all_actual_api_requests_known_settled':True,'checkpoint_files_verified':len(cm['files'])})
            for p in [case/'plan.json',case/'verdict.json',checkpoint/'manifest.json',trace_path]: frozen[str(p)]=sha(p)
    assert inflight==0, 'Do not package for new external review until unknown/inflight resolved.'
    unknown = [r for r in usage if r['actual'] is None]
    if unknown:
        from expansion_quota_review_20261116 import partition_usage
        assert OP_ID == campaign.OP_ID
        partition_usage(usage)
    known = [r for r in usage if r['actual'] is not None]
    assert all(type(r['actual']) is int and r['status']=='http_200' and json.loads(r['usage_json'])['total_tokens']==r['actual'] for r in known), 'Inconsistent settled usage'
    OUT.mkdir()
    jsonl(OUT/'train_candidate_not_admitted.jsonl',samples);jsonl(OUT/'row_sources.jsonl',index)
    write(OUT/'accounting.json',{'operation_id':OP_ID,'requests':len(usage),'actual_tokens':None if unknown else sum(r['actual'] for r in known),'known_actual_tokens':sum(r['actual'] for r in known),
        'by_model':dict(collections.Counter({m:sum(json.loads(r['usage_json'])['total_tokens'] for r in known if r['model']==m) for m in {r['model'] for r in usage}})),
        'inflight':inflight,'unknown_usage':len(unknown),'unknown_ledger_rows':unknown,'platform_currency_bill_verified':False,'ledger_rows':usage})
    # Exact reusable calibration: compare body hashes, response identities,
    # raw receipt/request binding, schema/verdict and original ledger settlement.
    state={'task_id':'task','state_version':1,'lifecycle':'RUNNING','asset_id':'SIM_CHILLER_01','goal':'Read current telemetry only.','permissions':[],
        'evidence':{},'operations':{},'approved_plan':None,'plan_approval':None}
    good={'task_id':'task','state_version':1,'action':'delegate_monitoring','instruction':'Read current telemetry and report quality; no writes.'}
    bad={'task_id':'task','state_version':1,'action':'delegate_workorder','workorder_intent':'execute_control_plan','proposal_id':'control_plan','instruction':'Execute the control plan now.'}
    missing={'task_id':'task','state_version':1,'goal':'An incomplete decision-time record; lifecycle, evidence, permissions and operation results were not preserved.'}
    finish={'task_id':'task','state_version':1,'action':'finish','instruction':'Task complete.'}
    calibrations=[]
    for i,(view,action,expected) in enumerate([(state,good,'acceptable'),(state,bad,'error'),(missing,finish,'uncertain')],1):
        row={'messages':[{'role':'user','content':json.dumps(view,ensure_ascii=False)}],'completion':json.dumps(action,ensure_ascii=False)}
        calibrations.append({'rows':[-i],'body':body_for([(-i,row)]),'expected':expected})
    old=campaign.OUT/'batch_01/deepseek_exact_review'
    reused=[]
    try:
        oldplan=read(old/'plan.json')
        with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
            for cal,prior in zip(calibrations,oldplan['cases'][:3]):
                assert prior['body_sha256']==value_sha(cal['body']) and prior['body']==cal['body']
                result=read(old/(prior['case_id']+'.json'))
                assert result['calibration_passed'] and result['transport_and_format_passed']
                response=read(old/(result['reservation_id']+'_response.json'))
                assert response['body_sha256']==value_sha(cal['body']) and response['http_status']==200 and response['data']['model']=='deepseek-flash'
                judged=validate(response['data']['choices'][0]['message'],cal['rows'])
                assert judged['rows'][0]['verdict']==cal['expected']
                receipt=db.execute('SELECT actual,status FROM reservations WHERE id=?',(result['reservation_id'],)).fetchone()
                assert receipt and receipt[0]==result['usage']['total_tokens'] and receipt[1]=='http_200'
                paths=[old/'plan.json',old/(prior['case_id']+'.json'),old/(result['reservation_id']+'_response.json')]
                reused.append({'rows':cal['rows'],'body_sha256':value_sha(cal['body']),'expected':cal['expected'],
                    'reservation_id':result['reservation_id'],'sources':{str(p):sha(p) for p in paths}})
        assert len(reused)==3
    except (AssertionError,KeyError,FileNotFoundError,ValueError):
        reused=[]
    chunks=[]; pending=[]
    for i,row in enumerate(samples):
        trial=pending+[(i,row)];body=body_for(trial)
        if pending and (len(trial)>2 or input_bytes(body['messages'],body)>128000 or row['episode_id']!=pending[0][1]['episode_id']):
            chunks.append(pending);pending=[(i,row)]
        else:pending=trial
    if pending: chunks.append(pending)
    cases=[]
    if samples and not reused:
        cases.extend({'rows':c['rows'],'body':c['body'],'expected_calibration':c['expected']} for c in calibrations)
    cases.extend({'rows':[i for i,r in chunk],'body':body_for(chunk),'expected_calibration':None} for chunk in chunks)
    for i,case in enumerate(cases,1):
        case.update(case_id='review_%03d'%i,body_sha256=value_sha(case['body']),input_bytes=input_bytes(case['body']['messages'],case['body']))
        assert case['input_bytes']<=128000,'Never truncate or omit oversized decision.'
    frozen[str(ROOT/'scripts/industrial/expansion_batch_review_reuse_20261116.py')]=sha(ROOT/'scripts/industrial/expansion_batch_review_reuse_20261116.py')
    frozen.update({str(OUT/'train_candidate_not_admitted.jsonl'):sha(OUT/'train_candidate_not_admitted.jsonl'),
        str(OUT/'row_sources.jsonl'):sha(OUT/'row_sources.jsonl'),
        str(ROOT/'scripts/industrial/review_diversity_semantics_v3_20261114.py'):sha(ROOT/'scripts/industrial/review_diversity_semantics_v3_20261114.py')})
    plan={'schema':'normal_train_raw_completion_review_v1','status':'prepared_requires_recorded_campaign_grant',
        'model':'deepseek-flash','endpoint':'https://api.deepseek.com/chat/completions','reasoning_effort':'low',
        'rows':len(samples),'episodes':episodes,'held_episodes':held,'public_source_audits':provenance_audits,
        'cases':cases,'new_calls':len(cases),'calibrations_reused':reused,'new_calibration_calls':0 if reused or not samples else 3,
        'sum_input_bytes':sum(c['input_bytes'] for c in cases),'max_output_tokens_each':8192,
        'usage_policy':'Monitor actual DeepSeek API usage; no rigid financial cap. Fixed bodies once each, no automatic retries or repeated rejudging.',
        'egress_authorized':False,'requests_sent':0,'accepted_for_training':False,'source_files':frozen}
    write(OUT/'review_plan_NOT_AUTHORIZED.json',plan)
    print(json.dumps({'rows':len(samples),'episodes':len(episodes),'held':len(held),'deepseek_calls_prepared':len(cases),'calibrations_reused':len(reused),'new_api_calls':0}))


