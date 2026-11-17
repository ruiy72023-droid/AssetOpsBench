"""Predeclared alternatives, then confirmation on disjoint training states. No dev tasks."""
import json,hashlib,sys,time
from pathlib import Path
import httpx
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src')]
from industrial_agent.normal_prompt_20261117 import chinese_messages
DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
OUT=ROOT/'artifacts/industrial/normal_primary_20261117/prompt_diagnostic_v2'
VARIANTS=['original','chinese','chinese_examples','chinese_facts_examples']
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):
    with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def main():
    OUT.mkdir(parents=True,exist_ok=False);prior=json.loads((OUT.parent/'prompt_diagnostic/plan.json').read_text());rows=[json.loads(s) for s in DATA.read_text().splitlines()]
    development=prior['cases'];used={c['train_row0'] for c in development};confirmation=[]
    for category in ['observe','retrieve','approval','execute','feedback','finish']:
        count=0
        for i,r in enumerate(rows):
            if i in used:continue
            a=json.loads(r['completion']);act=a['action'];inst=a.get('instruction','').lower()
            matches={'observe':act=='delegate_monitoring','retrieve':act=='delegate_knowledge','approval':act=='request_approval','execute':act=='delegate_workorder' and a.get('workorder_intent') in {'execute_workorder','execute_control_plan'},'feedback':act=='delegate_monitoring' and any(t in inst for t in ['verify_feedback','恢复','反馈']),'finish':act=='finish'}
            if not matches[category]:continue
            schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0]
            confirmation.append({'category':category,'train_row0':i,'episode_id':r['episode_id'],'expected':a,'messages':r['messages'],'schema':schema,'view':json.loads(r['messages'][-1]['content'])});used.add(i);count+=1
            if count==2:break
        assert count==2,category
    # Fixed before calls; confirmation rows never guide changes or variant selection.
    plan={'status':'fixed_before_requests','data':str(DATA),'data_sha256':sha(DATA),'variants':VARIANTS,'development':development,'confirmation':confirmation,'selection_rule':'Rank by strict semantic-target matches, then schema validity, then declared variant order. Adoption additionally requires >=9/12 development and >=9/12 confirmation matches, and no schema regression. Otherwise retain original and report unresolved capability gap; no claim that a prompt fix succeeded.','no_extra_iterations_on_confirmation':True,'model':'Qwen3-4B:base','max_tokens':4096,'temperature':0,'remote_requests':0,'model_parameters_updated':False};write(OUT/'plan.json',plan)
    results=[]
    def execute(client,cases,variants,split):
        output=[]
        for i,c in enumerate(cases):
            for variant in variants:
                messages=c['messages'] if variant=='original' else chinese_messages(c['view'],c['schema'],variant)
                body=json.loads(messages[-1]['content']);assert (body['current_state'] if variant=='chinese_facts_examples' else body)==c['view']
                req={'model':'Qwen3-4B:base','messages':messages,'max_tokens':4096,'temperature':0,'stream':False,'response_format':{'type':'json_object'}};prefix=f'{split}_{i:02d}_{variant}';write(OUT/(prefix+'_request.json'),req)
                response=client.post('http://127.0.0.1:18081/v1/chat/completions',json=req);response.raise_for_status();raw=response.json();write(OUT/(prefix+'_response.json'),raw);choice=raw['choices'][0];a=None;error=None;valid=False;match=False
                try:
                    a=json.loads(choice['message']['content']);valid=not list(Draft202012Validator(c['schema']).iter_errors(a));e=c['expected'];match=a['action']==e['action']
                    if e['action']=='delegate_workorder':match=match and a.get('workorder_intent')==e.get('workorder_intent') and a.get('proposal_id')==e.get('proposal_id') and not a.get('operation_id')
                    if e['action']=='request_approval':match=match and a.get('proposal_id')==e.get('proposal_id')
                    if c['category']=='feedback':match=match and any(t in a.get('instruction','').lower() for t in ['verify_feedback','恢复','反馈'])
                    match=match and valid and choice['finish_reason']=='stop'
                except (ValueError,KeyError,TypeError) as ex:error=str(ex)
                r={'split':split,'category':c['category'],'train_row0':c['train_row0'],'variant':variant,'expected':c['expected'],'actual':a,'schema_valid':valid,'semantic_target_match':match,'error':error,'usage':raw['usage'],'finish_reason':choice['finish_reason'],'episode_success_claimed':False};write(OUT/(prefix+'_result.json'),r);output.append(r);results.append(r);print(json.dumps({k:r[k] for k in ['split','category','variant','semantic_target_match','schema_valid']}),flush=True)
        return output
    with httpx.Client(trust_env=False,timeout=300) as client:
        health=client.get('http://127.0.0.1:18081/health').json();assert health['model']=='Qwen3-4B:base';write(OUT/'server.json',health)
        dev=execute(client,development,VARIANTS,'development')
        def count(rs,v):return {'target_matches':sum(r['semantic_target_match'] for r in rs if r['variant']==v),'schema_valid':sum(r['schema_valid'] for r in rs if r['variant']==v)}
        counts={v:count(dev,v) for v in VARIANTS};candidate=max(VARIANTS[1:],key=lambda v:(counts[v]['target_matches'],counts[v]['schema_valid'],-VARIANTS.index(v)));write(OUT/'selected_before_confirmation.json',{'candidate':candidate,'development':counts,'confirmation_not_used_for_selection':True})
        confirm=execute(client,confirmation,['original',candidate],'confirmation');cc={v:count(confirm,v) for v in ['original',candidate]};adopt=counts[candidate]['target_matches']>=9 and cc[candidate]['target_matches']>=9 and counts[candidate]['schema_valid']>=counts['original']['schema_valid'] and cc[candidate]['schema_valid']>=cc['original']['schema_valid']
    write(OUT/'summary.json',{'status':'completed_training_state_development_and_confirmation','development_counts':counts,'confirmation_counts':cc,'candidate':candidate,'selected_prompt':candidate if adopt else 'original','adopted':adopt,'local_requests':len(results),'remote_requests':0,'new_training_rows':0,'model_parameters_updated':False,'dev_test_tasks_executed':0,'plan_sha256':sha(OUT/'plan.json'),'scope':'Single-decision training states only. Confirmation states disjoint by row, not independent held-out mechanisms. Strict target matches do not establish episode success.','results':results})
if __name__=='__main__':main()
