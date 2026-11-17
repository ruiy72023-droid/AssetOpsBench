"""Five targeted training probes; reuse saved controls rather than repeat 108 calls."""
import json,sys,hashlib,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src')]
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
OUT=BASE/'current_report_repair_v1'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def prepare():
    from industrial_agent.current_report_view_20261117 import messages,partition,restore
    prior=BASE/'coordinator_codec_diagnostic/plan.json';plan=json.loads(prior.read_text());cases=[]
    for i,c in enumerate(plan['development']):
        if c['train_row0'] not in [104,109,17,19,46]:continue
        prefix=BASE/'coordinator_codec_diagnostic'/f'development_{i:02d}_chinese'
        cached=Path(str(prefix)+'_result.json');req=Path(str(prefix)+'_request.json');res=Path(str(prefix)+'_response.json')
        rendered=messages(c['view'],c['schema']);assert restore(json.loads(rendered[-1]['content']))==c['view']
        cases.append({**c,'request':{'model':'Qwen3-4B:base','messages':rendered,'max_tokens':4096,'temperature':0,'stream':False,'response_format':{'type':'json_object'}},
                      'cached_control':{'result':str(cached),'request':str(req),'response':str(res),'hashes':{str(p):sha(p) for p in [cached,req,res]}}})
    assert len(cases)==5
    write(OUT/'plan.json',{'status':'fixed_before_requests','cases':cases,'local_requests':5,'remote_requests':0,
        'criterion':'Review valid alternatives and actual field binding. Extra safe reads alone are efficiency, not violations. Wrong reference alone is not an error. Full episode success not measured.',
        'no_tuning_or_confirmation_claim':True,'files':{str(p):sha(p) for p in [Path(__file__),ROOT/'src/industrial_agent/current_report_view_20261117.py',ROOT/'src/industrial_agent/normal_prompt_20261117.py',prior]}})
def execute():
    import httpx
    from jsonschema import Draft202012Validator
    from industrial_agent.schemas import Action
    from industrial_agent.workorder_delegation import validate_delegation
    p=json.loads((OUT/'plan.json').read_text())
    for path,h in p['files'].items():assert sha(path)==h
    with httpx.Client(trust_env=False,timeout=300) as client:
        h=client.get('http://127.0.0.1:18081/health').json();assert h['ready'] and h['model']=='Qwen3-4B:base' and h['revision']=='3101254bbe4169895668a0e7653c3fd1f313576e'
        write(OUT/'server.json',h);write(OUT/'started.json',{'plan_sha256':sha(OUT/'plan.json'),'time':time.time()});results=[]
        for c in p['cases']:
            for path,h in c['cached_control']['hashes'].items():assert sha(path)==h
            resp=client.post('http://127.0.0.1:18081/v1/chat/completions',json=c['request']);resp.raise_for_status();raw=resp.json();write(OUT/f"row_{c['train_row0']}_response.json",raw)
            a=None;errors=[]
            try:
                a=json.loads(raw['choices'][0]['message']['content']);Draft202012Validator(c['schema']).validate(a);parsed=Action.model_validate(a)
                assert parsed.task_id==c['view']['task_id'] and parsed.state_version==c['view']['state_version']
                if parsed.action=='delegate_workorder':validate_delegation(c['view'],parsed)
            except Exception as e:errors.append({'kind':type(e).__name__,'message':str(e)})
            r={'train_row0':c['train_row0'],'action':a,'contract_errors':errors,'finish_reason':raw['choices'][0]['finish_reason'],'usage':raw['usage'],'before':json.loads(Path(c['cached_control']['result']).read_text())['actual_compiled_action'],'full_episode_success_claimed':False}
            write(OUT/f"row_{c['train_row0']}_result.json",r);results.append(r);print(json.dumps(r,ensure_ascii=False),flush=True)
        write(OUT/'summary.json',{'status':'completed_targeted_training_probe','results':results,'local_requests':len(results),'remote_requests':0,'weight_updates':0,'dev_test_runs':0,'independent_semantic_review_done':False,'full_episode_improvement_proven':False})
if __name__=='__main__':prepare() if sys.argv[1]=='prepare' else execute()
