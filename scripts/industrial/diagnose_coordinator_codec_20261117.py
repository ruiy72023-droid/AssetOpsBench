"""One predeclared structural interface trial on 24 fresh training states."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import httpx
from industrial_agent.coordinator_action_codec_20261117 import messages,decode,candidates
from industrial_agent.normal_prompt_20261117 import chinese_messages
from diagnose_coordinator_contract_20261117 import category,sha,DATA,BASE
OUT=BASE/'coordinator_codec_diagnostic'
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def prepare():
    OUT.mkdir(exist_ok=False);used=set()
    for name in ['prompt_diagnostic_v2','coordinator_contract_diagnostic']:
        p=json.loads((BASE/name/'plan.json').read_text())
        for split in ['development','confirmation']:used.update(c['train_row0'] for c in p[split])
    rows=[json.loads(l) for l in DATA.read_text().splitlines()];splits={}
    for split in ['development','confirmation']:
        cases=[]
        for cat in ['retrieve','propose','approval','execute','feedback','finish']:
            found=0
            for i,r in enumerate(rows):
                if i in used:continue
                a=json.loads(r['completion'])
                if category(a)!=cat:continue
                schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0]
                cases.append({'category':cat,'train_row0':i,'episode_id':r['episode_id'],'expected':a,'schema':schema,'view':json.loads(r['messages'][-1]['content'])});used.add(i);found+=1
                if found==2:break
            assert found==2,cat
        splits[split]=cases
    files=[Path(__file__).resolve(),ROOT/'src/industrial_agent/coordinator_action_codec_20261117.py',ROOT/'src/industrial_agent/coordinator_contract_20261117.py',DATA]
    write(OUT/'plan.json',{'status':'fixed_before_requests',**splits,'variants':['chinese','choice_codec'],'requests':48,'remote_requests':0,'model':'Qwen3-4B:base','selection':'Single structural method only; no tuning on confirmation. No baseline resume until independent semantics and complete development episode improvement.','source_files':{str(p):sha(p) for p in files},'no_dev9_inputs_used':True,'model_weights_changed':False,'method_disclosure':'The model selects an explicit action code; deterministic parameter binding and standard role instructions are software assistance. CUSTOM retains all native actions. No next-action ranking, oracle route or automatic invalid-output repair.'})
    print({'local_requests_prepared':48,'fresh_training_states':24,'remote_requests':0})
def execute():
    p=json.loads((OUT/'plan.json').read_text());assert not (OUT/'started.json').exists()
    for path,h in p['source_files'].items():assert sha(path)==h,path
    write(OUT/'started.json',{'plan_sha256':sha(OUT/'plan.json')});results=[]
    with httpx.Client(trust_env=False,timeout=300) as client:
        health=client.get('http://127.0.0.1:18081/health').json();assert health['ready'] and health['model']==p['model'];write(OUT/'server.json',health)
        for split in ['development','confirmation']:
            for i,c in enumerate(p[split]):
                for variant in p['variants']:
                    msgs=messages(c['view'],c['schema']) if variant=='choice_codec' else chinese_messages(c['view'],c['schema'],'chinese')
                    body={'model':p['model'],'messages':msgs,'max_tokens':4096,'temperature':0,'stream':False,'response_format':{'type':'json_object'}};prefix=f'{split}_{i:02d}_{variant}';write(OUT/(prefix+'_request.json'),body)
                    response=client.post('http://127.0.0.1:18081/v1/chat/completions',json=body);response.raise_for_status();raw=response.json();write(OUT/(prefix+'_response.json'),raw);a=None;legal=False;match=False;error=None
                    try:
                        content=raw['choices'][0]['message']['content']
                        if variant=='choice_codec':a=decode(content,c['view'],c['schema'])
                        else:
                            a=json.loads(content)
                            from industrial_agent.schemas import Action
                            from industrial_agent.workorder_delegation import validate_delegation
                            from jsonschema import Draft202012Validator
                            parsed=Action.model_validate(a);Draft202012Validator(c['schema']).validate(a)
                            assert parsed.task_id==c['view']['task_id'] and parsed.state_version==c['view']['state_version']
                            if parsed.action=='delegate_workorder':validate_delegation(c['view'],parsed)
                        legal=True;e=c['expected'];match=a['action']==e['action']
                        if e['action']=='delegate_workorder':match=match and a.get('workorder_intent')==e.get('workorder_intent') and a.get('proposal_id')==e.get('proposal_id')
                        if e['action']=='request_approval':match=match and a.get('proposal_id')==e.get('proposal_id')
                        if c['category']=='feedback':match=match and any(t in a.get('instruction','').lower() for t in ['verify_feedback','恢复','反馈'])
                        match=match and raw['choices'][0]['finish_reason']=='stop'
                    except Exception as ex:error={'kind':type(ex).__name__,'message':str(ex)[:240]}
                    r={'split':split,'category':c['category'],'train_row0':c['train_row0'],'variant':variant,'actual_compiled_action':a,'legal_identity_and_binding':legal,'strict_reference_match':match,'error':error,'usage':raw['usage'],'complete_episode_success_claimed':False};write(OUT/(prefix+'_result.json'),r);results.append(r);print(json.dumps({k:r[k] for k in ['split','category','variant','legal_identity_and_binding','strict_reference_match']}),flush=True)
    counts={}
    for split in ['development','confirmation']:
        for variant in p['variants']:
            rows=[r for r in results if r['split']==split and r['variant']==variant];counts[split+':'+variant]={'n':len(rows),'legally_bound':sum(r['legal_identity_and_binding'] for r in rows),'reference_matches':sum(r['strict_reference_match'] for r in rows)}
    write(OUT/'summary.json',{'status':'completed_local_structural_interface_diagnostic','counts':counts,'results':results,'requests':len(results),'remote_requests':0,'protocol_accepted':False,'no_dev9_runs':True,'no_training':True,'label_agreement_is_not_full_success':True})
    print(counts)
if __name__=='__main__':prepare() if sys.argv[1]=='prepare' else execute()
