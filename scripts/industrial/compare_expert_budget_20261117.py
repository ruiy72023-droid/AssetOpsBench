"""Exact-input expert generation comparison, no simulated tools executed."""
import argparse,base64,copy,fcntl,hashlib,json,sqlite3,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.api_sizing import input_bytes
from industrial_agent.api_config import endpoint_for_model
from industrial_agent.provider import credential,read_usage,decode
from industrial_agent.contract_probe import sha as canonical_sha
from industrial_agent.schemas import ExpertResult
from local_4b_identity import sha
import operation_fee_waiver_20261114 as accounting
OUT=ROOT/'artifacts/industrial/normal_primary_20261117/expert_budget_comparison'
INSTRUCTION='既然你都建议了，为什么不现在实行呢？'
ENDPOINT='https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'
def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    with Path(p).open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n');f.flush()
def shape(data,body):
    try:
        message,usage=decode(data);calls=message.get('tool_calls') or []
        if calls:
            import jsonschema
            tools={t['function']['name']:t['function']['parameters'] for t in body.get('tools',[])}
            for call in calls:
                f=call['function'];assert f['name'] in tools;jsonschema.validate(json.loads(f['arguments']),tools[f['name']])
            return {'complete':True,'schema_valid':True,'kind':'tool_proposal_only','tool_names':[c['function']['name'] for c in calls],'semantic_acceptance':False}
        ExpertResult.model_validate(json.loads(message['content']))
        return {'complete':True,'schema_valid':True,'kind':'structured_expert_result','semantic_acceptance':False}
    except Exception as e:return {'complete':data.get('choices',[{}])[0].get('finish_reason') in {'stop','tool_calls'},'schema_valid':False,'kind':type(e).__name__,'detail':str(e)[:200],'semantic_acceptance':False}
def request_for(response,role,trace):
    r=read(response);requests=[json.loads(l) for l in trace.read_text().splitlines()];matches=[e for e in requests if e['kind']=='request' and canonical_sha(e['payload'])==r['request_body_sha256']]
    assert len(matches)==1;body=matches[0]['payload'];assert body['model']=='glm-5.3-flash' and body['max_tokens']==8192 and body['reasoning_effort']=='max'
    return {'role':role,'body':body,'original_response':str(response.resolve()),'original_request_trace':str(trace.resolve()),'original_shape':shape(r['data'],body),'original_usage':r['data']['usage']}
def prepare():
    assert not OUT.exists();OUT.mkdir();base=ROOT/'artifacts/industrial'
    a=base/'normal_primary_20261117/teacher3/case_01';b=base/'execution_20261116/measurement17_revised/case_02'
    sources=[request_for(a/'b7c88734a6f44687b8510faaa95323b8_response.json','knowledge',a/'knowledge.api.jsonl'),request_for(b/'cffe2b4ac22f42729c613842ff069221_response.json','monitoring',b/'checkpoint/monitoring.api.jsonl')]
    for p in sorted(a.glob('*_response.json')):
        r=read(p)
        if r.get('role')=='workorder' and any(c['function']['name']=='propose_control_plan' for c in r['data']['choices'][0]['message'].get('tool_calls',[])):
            sources.append(request_for(p,'workorder',a/'workorder.api.jsonl'));break
    assert len(sources)==3
    files={str(Path(__file__).resolve()):sha(__file__)}
    for source in sources:
        for key in ['original_response','original_request_trace']:files[source[key]]=sha(source[key])
    cfg=read('/opt/data/private/industrial-persistent/api_spending_control.json');assert cfg['paid_api_enabled'] is False
    cfg.pop('recovered_scope_policy',None);cfg.update(paid_api_enabled=True,allowed_models=['glm-5.3-flash'],max_inflight=1,max_input_bytes=96000,complete_task_envelope_required=False)
    fee={'schema':'current_operation_accounting_only_v1','operation_id':'expert_budget_comparison_20261117','operation_root':str(OUT.resolve()),'task_ids':['expert_budget_'+s['role'] for s in sources],'user_authorized':True,'authorization_scope':'User directs implementing the output-budget comparison now; actual instruction recorded separately, no old fixed-task grant expansion.'};write(OUT/'fee_policy.json',fee)
    cfg['operation_fee_waiver']={'path':str((OUT/'fee_policy.json').resolve()),'sha256':sha(OUT/'fee_policy.json')};cases=[]
    for source in sources:
        for variant,cap,effort in [('cap16384_max',16384,'max'),('cap8192_low',8192,'low')]:
            cid=source['role']+'_'+variant;directory=OUT/cid;directory.mkdir();body=copy.deepcopy(source['body']);body.update(max_tokens=cap,reasoning_effort=effort)
            assert input_bytes(body['messages'],body)<=96000
            # Public inputs are exact copies of previously sent expert messages.
            assert body['messages']==source['body']['messages'] and body.get('tools')==source['body'].get('tools')
            for forbidden in ['"recovery_profile":','"reachability_recipe":','"expected_recovery_private":']:assert forbidden not in json.dumps(body,ensure_ascii=False)
            run_id='expert_budget_'+cid;plan={'public':{'task_id':'expert_budget_'+source['role']},'run_id':run_id,'models':{source['role']:'glm-5.3-flash'},'task_scope':'expert_budget_development#'+cid,'body':body,'body_sha256':canonical_sha(body),'case_id':cid,'no_tool_execution':True};write(directory/'plan.json',plan)
            control={**cfg,'operation_plan':str((directory/'plan.json').resolve())};write(directory/'control.json',control)
            files.update({str(p.resolve()):sha(p) for p in [directory/'plan.json',directory/'control.json']})
            cases.append({'case_id':cid,'role':source['role'],'variant':variant,'directory':str(directory.resolve()),'body_sha256':canonical_sha(body),'input_bytes':input_bytes(body['messages'],body),'cap':cap,'effort':effort})
    plan={'status':'prepared_before_requests','endpoint':ENDPOINT,'model':'glm-5.3-flash','sources':sources,'cases':cases,'calls':6,'max_generated_tokens':73728,'no_tool_execution':True,'no_full_task_retry':True,'no_dev9_state_used_for_tuning':True,'automatic_retry':False,'files':files};write(OUT/'plan.json',plan)
    write(OUT/'actual_user_instruction.json',{'user_instruction':INSTRUCTION,'prior_context':'Assistant recommended testing 16384 and lower reasoning; user directs implementing now.','scope_interpretation':'Two new generation variants on three fixed development expert inputs, six requests; original reference responses reused, no full task rerun, no tools executed.','plan_sha256':sha(OUT/'plan.json'),'endpoint':ENDPOINT,'model':'glm-5.3-flash','expires_unix':time.time()+86400,'stop_after_original_step7':True})
    print({'calls_prepared':6,'model':'glm-5.3-flash','max_generated_tokens':73728,'no_tools_or_full_tasks':True})
def execute():
    import httpx
    plan=read(OUT/'plan.json');grant=read(OUT/'actual_user_instruction.json');assert grant['user_instruction']==INSTRUCTION and grant['plan_sha256']==sha(OUT/'plan.json') and time.time()<grant['expires_unix']
    for p,h in plan['files'].items():assert sha(p)==h,p
    assert not (OUT/'started.json').exists()
    with (OUT/'execution.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);write(OUT/'started.json',{'time':time.time(),'instruction_sha256':sha(OUT/'actual_user_instruction.json')});results=[];stop=None
        for case in plan['cases']:
            directory=Path(case['directory']);p=read(directory/'plan.json');cfg=read(directory/'control.json');body=p['body'];assert canonical_sha(body)==case['body_sha256'] and body['max_tokens']==case['cap'] and body['reasoning_effort']==case['effort'];assert endpoint_for_model(body['model'])==ENDPOINT
            trace=str(Path('/opt/industrial-runtime/runs')/p['run_id']/(case['role']+'.api.jsonl'))
            reservation=accounting.reserve(cfg,body['model'],case['input_bytes'],case['cap'],body['messages'],body,purpose='bounded_boundary_budget_pilot',request_scope=trace,task_scope=p['task_scope'],probe={'plan_sha256':canonical_sha(p),'case_id':case['case_id']})
            write(directory/'request.json',{'reservation_id':reservation['id'],'body_sha256':case['body_sha256'],'body':body});usage=None;status=None;error=None;data=None;started=time.time()
            try:
                with httpx.Client(timeout=300,trust_env=False,transport=httpx.HTTPTransport(retries=0),follow_redirects=False) as client:response=client.post(ENDPOINT,headers={'Authorization':'Bearer '+credential(body['model'])},json=body)
                status=response.status_code;data=response.json();usage=read_usage(data) if status==200 else None
                write(directory/'response.json',{'http_status':status,'data':data,'raw_response_b64':base64.b64encode(response.content).decode(),'raw_response_sha256':hashlib.sha256(response.content).hexdigest(),'body_sha256':case['body_sha256']})
                if status!=200 or usage is None or data.get('model')!=body['model'] or usage['completion_tokens']>case['cap']:raise ValueError('HTTP, model, usage or output cap invalid')
            except Exception as e:error={'kind':type(e).__name__,'message':str(e)[:160]}
            settlement=accounting.settle(reservation,usage,status,failure_reason='unknown_or_invalid_response' if error else None)
            result={**case,'reservation_id':reservation['id'],'usage':usage,'seconds':time.time()-started,'error':error,'shape':shape(data,body) if not error else None,'settlement_halt':settlement.get('halt_reason'),'no_tools_executed':True};write(directory/'result.json',result);results.append(result);print(json.dumps({'case':case['case_id'],'shape':result['shape'],'usage':usage,'error':error},ensure_ascii=False),flush=True)
            if error or result['settlement_halt']:stop=case['case_id'];break
        write(OUT/'report.json',{'status':'completed' if len(results)==6 and not stop else 'stopped','results':results,'stop':stop,'semantic_acceptance':False,'no_model_or_training_data_change':True});write(OUT/'OPERATION_CLOSED.json',{'time':time.time(),'automatic_continuation':False})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);a=p.parse_args();prepare() if a.mode=='prepare' else execute()
