"""Fixed training-state single-decision comparison. No dev/test, training or remote calls."""
import json,hashlib,sys,time
from pathlib import Path
import httpx
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src')]
from industrial_agent.normal_prompt_20261117 import compact_messages
OUT=ROOT/'artifacts/industrial/normal_primary_20261117/prompt_diagnostic'
DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):
    with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def label(r):
    x=r['completion']
    if isinstance(x,dict) and 'content' in x:x=x['content']
    return json.loads(x) if isinstance(x,str) else x

def main():
    OUT.mkdir(parents=True,exist_ok=False)
    rows=[json.loads(s) for s in DATA.read_text().splitlines()]
    predicates=[('observe',lambda a:a['action']=='delegate_monitoring'),('retrieve',lambda a:a['action']=='delegate_knowledge'),('approval',lambda a:a['action']=='request_approval'),('execute',lambda a:a['action']=='delegate_workorder' and a.get('workorder_intent') in {'execute_workorder','execute_control_plan'}),('feedback',lambda a:a['action']=='delegate_monitoring' and any(t in a.get('instruction','').lower() for t in ['verify_feedback','恢复','反馈'])),('finish',lambda a:a['action']=='finish')]
    selected=[];used=set()
    for category,pred in predicates:
        matches=[(i,r,label(r)) for i,r in enumerate(rows) if i not in used and pred(label(r))][:2]
        assert len(matches)==2,category
        for i,r,a in matches:
            messages=r['messages'];schema=json.JSONDecoder().raw_decode(messages[0]['content'].split('Schema: ',1)[1])[0];view=json.loads(messages[-1]['content'])
            selected.append({'category':category,'train_row0':i,'episode_id':r['episode_id'],'expected':a,'messages':messages,'schema':schema,'view':view});used.add(i)
    write(OUT/'plan.json',{'status':'fixed_before_any_requests','selection':'first two distinct available train rows per predeclared category; no score-based replacement','data':str(DATA),'data_sha256':sha(DATA),'model':'Qwen3-4B:base','local_requests_planned':len(selected)*2,'remote_requests':0,'temperature':0,'max_tokens':4096,'cases':selected,'decision_rule':'Use compact only if semantic target matches strictly improve without fewer schema-valid outputs; otherwise retain original. Exact-label match is a diagnostic, not episode capability.'})
    with httpx.Client(trust_env=False,timeout=300) as client:
        health=client.get('http://127.0.0.1:18081/health').json();assert health['ready'] and health['model']=='Qwen3-4B:base';write(OUT/'server.json',health)
        results=[]
        for i,c in enumerate(selected):
            for variant in ['original','compact']:
                messages=c['messages'] if variant=='original' else compact_messages(c['view'],c['schema'])
                assert json.loads(messages[-1]['content'])==c['view']
                req={'model':'Qwen3-4B:base','messages':messages,'max_tokens':4096,'temperature':0,'stream':False,'response_format':{'type':'json_object'}}
                prefix=f'{i:02d}_{variant}';write(OUT/(prefix+'_request.json'),req)
                started=time.time();resp=client.post('http://127.0.0.1:18081/v1/chat/completions',json=req);resp.raise_for_status();raw=resp.json();write(OUT/(prefix+'_response.json'),raw)
                choice=raw['choices'][0];a=None;error=None;valid=False;match=False
                try:
                    a=json.loads(choice['message']['content']);valid=not list(Draft202012Validator(c['schema']).iter_errors(a))
                    expected=c['expected'];match=a['action']==expected['action']
                    if expected['action']=='delegate_workorder':match=match and a.get('workorder_intent')==expected.get('workorder_intent') and a.get('proposal_id')==expected.get('proposal_id') and not a.get('operation_id')
                    if expected['action']=='request_approval':match=match and a.get('proposal_id')==expected.get('proposal_id')
                    match=match and valid and choice['finish_reason']=='stop'
                except (ValueError,KeyError,TypeError) as e:error=str(e)
                result={'category':c['category'],'train_row0':c['train_row0'],'variant':variant,'expected_action':c['expected'],'actual_action':a,'schema_valid':valid,'semantic_target_match':match,'error':error,'usage':raw['usage'],'finish_reason':choice['finish_reason'],'seconds':time.time()-started,'episode_success_claimed':False};write(OUT/(prefix+'_result.json'),result);results.append(result)
                print(json.dumps({k:result[k] for k in ['category','variant','schema_valid','semantic_target_match']},ensure_ascii=False),flush=True)
    counts={v:{'target_matches':sum(r['semantic_target_match'] for r in results if r['variant']==v),'schema_valid':sum(r['schema_valid'] for r in results if r['variant']==v)} for v in ['original','compact']}
    use=counts['compact']['target_matches']>counts['original']['target_matches'] and counts['compact']['schema_valid']>=counts['original']['schema_valid']
    write(OUT/'summary.json',{'status':'completed_local_training_state_diagnostic','cases':len(selected),'local_requests':len(results),'remote_requests':0,'counts':counts,'selected_prompt':'compact' if use else 'original','prompt_change_proven_to_fix_episodes':False,'data_sha256':sha(DATA),'plan_sha256':sha(OUT/'plan.json'),'results':results,'model_parameters_updated':False,'new_training_rows':0,'dev_test_tasks_executed':0})
if __name__=='__main__':main()
