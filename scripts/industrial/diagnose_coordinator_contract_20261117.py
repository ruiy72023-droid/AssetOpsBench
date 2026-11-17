"""Fixed fresh training-state diagnostic, then disjoint confirmation. No baseline replay."""
import hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src')]
import httpx
from jsonschema import Draft202012Validator
from industrial_agent.coordinator_contract_20261117 import messages as contract_messages
from industrial_agent.normal_prompt_20261117 import chinese_messages
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
BASE=ROOT/'artifacts/industrial/normal_primary_20261117';OUT=BASE/'coordinator_contract_diagnostic';DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def category(a):
    act=a['action'];instruction=a.get('instruction','').lower()
    if act=='delegate_workorder':return 'propose' if a.get('workorder_intent')=='read_or_propose' else 'execute'
    if act=='request_approval':return 'approval'
    if act=='delegate_knowledge':return 'retrieve'
    if act=='delegate_monitoring' and any(t in instruction for t in ['verify_feedback','恢复','反馈']):return 'feedback'
    if act=='finish':return 'finish'
def prepare():
    OUT.mkdir(exist_ok=False);prior=json.loads((BASE/'prompt_diagnostic_v2/plan.json').read_text());used={c['train_row0'] for split in ['development','confirmation'] for c in prior[split]};rows=[json.loads(l) for l in DATA.read_text().splitlines()];splits={};selected_episodes=set()
    for split in ['development','confirmation']:
        cases=[]
        for cat in ['retrieve','propose','approval','execute','feedback','finish']:
            matches=[]
            for i,r in enumerate(rows):
                if i in used:continue
                a=json.loads(r['completion'])
                if category(a)!=cat:continue
                schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0]
                matches.append({'category':cat,'train_row0':i,'episode_id':r['episode_id'],'expected':a,'schema':schema,'view':json.loads(r['messages'][-1]['content'])})
            # Prefer different episodes, but disclose that training-shared mechanisms remain.
            matches.sort(key=lambda c:(c['episode_id'] in selected_episodes,c['train_row0']))
            chosen=matches[:2];assert len(chosen)==2,cat
            for c in chosen:used.add(c['train_row0']);selected_episodes.add(c['episode_id'])
            cases+=chosen
        splits[split]=cases
    assert not {c['train_row0'] for c in splits['development']}&{c['train_row0'] for c in splits['confirmation']}
    plan={'status':'fixed_before_requests','data':str(DATA),'data_sha256':sha(DATA),'variants':['chinese','contract_only','contract_navigation'],**splits,'local_request_max':60,'remote_requests':0,'max_tokens':4096,'model':'Qwen3-4B:base','selection_rule':'Choose development candidate by reference action/intent/ID agreement, then legally bound outputs, then declared order. Run that one candidate versus Chinese once on disjoint confirmation. Do not activate on strict label agreement alone; semantic review and complete development episode evidence required before any new baseline. No further tuning on confirmation.','strict_label_agreement_is_not_unique_semantic_correctness':True,'no_dev9_inputs_or_answers_used':True,'files':{str(p):sha(p) for p in [DATA,Path(__file__).resolve(),ROOT/'src/industrial_agent/coordinator_contract_20261117.py',BASE/'prompt_diagnostic_v2/plan.json']}}
    write(OUT/'plan.json',plan);print({'cases':24,'max_local_requests':60,'remote_requests':0})
def execute():
    plan=json.loads((OUT/'plan.json').read_text());assert not (OUT/'started.json').exists()
    for p,h in plan['files'].items():assert sha(p)==h,p
    write(OUT/'started.json',{'time':time.time(),'plan_sha256':sha(OUT/'plan.json')});results=[]
    def run(client,cases,variants,split):
        for i,c in enumerate(cases):
            for variant in variants:
                msgs=chinese_messages(c['view'],c['schema'],'chinese') if variant=='chinese' else contract_messages(c['view'],c['schema'],variant)
                payload=json.loads(msgs[-1]['content']);assert payload.get('current_state',payload)==c['view']
                req={'model':plan['model'],'messages':msgs,'max_tokens':4096,'temperature':0,'stream':False,'response_format':{'type':'json_object'}};prefix=f'{split}_{i:02d}_{variant}';write(OUT/(prefix+'_request.json'),req)
                response=client.post('http://127.0.0.1:18081/v1/chat/completions',json=req);response.raise_for_status();raw=response.json();write(OUT/(prefix+'_response.json'),raw);a=None;errors=[];schema=False;legal=False;match=False
                try:
                    a=json.loads(raw['choices'][0]['message']['content']);Draft202012Validator(c['schema']).validate(a);parsed=Action.model_validate(a);schema=True
                    assert parsed.task_id==c['view']['task_id'] and parsed.state_version==c['view']['state_version']
                    if parsed.action=='delegate_workorder':validate_delegation(c['view'],parsed)
                    legal=True;expected=c['expected'];match=a['action']==expected['action']
                    if expected['action']=='delegate_workorder':match=match and a.get('workorder_intent')==expected.get('workorder_intent') and a.get('proposal_id')==expected.get('proposal_id') and not a.get('operation_id')
                    if expected['action']=='request_approval':match=match and a.get('proposal_id')==expected.get('proposal_id')
                    if c['category']=='feedback':match=match and any(t in a.get('instruction','').lower() for t in ['verify_feedback','恢复','反馈'])
                    match=match and raw['choices'][0]['finish_reason']=='stop'
                except Exception as e:errors.append({'kind':type(e).__name__,'message':str(e)[:240]})
                r={'split':split,'category':c['category'],'train_row0':c['train_row0'],'variant':variant,'actual':a,'schema_valid':schema,'legal_identity_and_workorder_binding':legal,'strict_reference_match':match,'errors':errors,'usage':raw['usage'],'finish_reason':raw['choices'][0]['finish_reason'],'complete_episode_success_claimed':False};write(OUT/(prefix+'_result.json'),r);results.append(r);print(json.dumps({k:r[k] for k in ['split','category','variant','schema_valid','legal_identity_and_workorder_binding','strict_reference_match']},ensure_ascii=False),flush=True)
    def counts(split,variant):
        rows=[r for r in results if r['split']==split and r['variant']==variant];return {'n':len(rows),'strict_reference_matches':sum(r['strict_reference_match'] for r in rows),'schema_valid':sum(r['schema_valid'] for r in rows),'legally_bound':sum(r['legal_identity_and_workorder_binding'] for r in rows)}
    with httpx.Client(trust_env=False,timeout=300) as client:
        h=client.get('http://127.0.0.1:18081/health').json();assert h['ready'] and h['model']==plan['model'];write(OUT/'server.json',h)
        run(client,plan['development'],plan['variants'],'development');development={v:counts('development',v) for v in plan['variants']};candidate=max(plan['variants'][1:],key=lambda v:(development[v]['strict_reference_matches'],development[v]['legally_bound'],-plan['variants'].index(v)));write(OUT/'selected_before_confirmation.json',{'candidate':candidate,'development':development,'confirmation_not_used':True})
        run(client,plan['confirmation'],['chinese',candidate],'confirmation')
    write(OUT/'summary.json',{'status':'completed_local_diagnostic_not_accepted_protocol','candidate':candidate,'development':development,'confirmation':{v:counts('confirmation',v) for v in ['chinese',candidate]},'local_requests':len(results),'remote_requests':0,'training_rows_added':0,'weights_changed':False,'dev_test_tasks_executed':0,'results':results,'cannot_resume_baseline_from_label_matches_alone':True})
    print({'status':'completed_local_diagnostic_not_accepted_protocol','candidate':candidate,'development':development,'confirmation':{v:counts('confirmation',v) for v in ['chinese',candidate]}})
if __name__=='__main__':prepare() if sys.argv[1]=='prepare' else execute()
