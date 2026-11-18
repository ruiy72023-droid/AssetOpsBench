"""Finite local-only factorial screen on fresh train states. No dispatch or egress."""
import argparse,copy,hashlib,json,sys,collections
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.coordinator_readiness_20261118 import messages,action_schema,validate_fields
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.schemas import Action
from industrial_agent.current_report_view_20261117 import partition
from jsonschema import Draft202012Validator
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
OUT=BASE/'coordinator_readiness_20261118_v1/local_probe'
DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
ARMS={
 'native_greedy':{'context':'native','sampling':{'temperature':0}},
 'native_sample':{'context':'native','sampling':{'temperature':.6,'top_p':.95,'top_k':20,'min_p':0}},
 'yarn_greedy':{'context':'yarn','sampling':{'temperature':0}},
 'yarn_sample':{'context':'yarn','sampling':{'temperature':.6,'top_p':.95,'top_k':20,'min_p':0}},
}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,x):
 with Path(p).open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def label(r):return json.loads(r['completion']) if isinstance(r['completion'],str) else r['completion']
def category(a):
 if a['action']=='delegate_workorder':return 'propose' if a.get('workorder_intent')=='read_or_propose' else 'execute'
 return {'delegate_monitoring':'observe','delegate_knowledge':'retrieve','request_approval':'approval','finish':'finish'}.get(a['action'])
def prepare():
 OUT.mkdir(exist_ok=False)
 rows=[json.loads(l) for l in DATA.read_text().splitlines()];old=set();old_episodes=set()
 def visit(x):
  if isinstance(x,dict):
   if isinstance(x.get('train_row0'),int):old.add(x['train_row0'])
   for v in x.values():visit(v)
  elif isinstance(x,list):
   for v in x:visit(v)
 paths=[]
 for name in ['prompt_diagnostic','prompt_diagnostic_v2','coordinator_contract_diagnostic','coordinator_codec_diagnostic','baseline_performance_v1']:
  p=BASE/name/'plan.json'
  if p.exists():paths.append(p);visit(read(p))
 for i in old:old_episodes.add(rows[i]['episode_id'])
 oldscreen=read(BASE/'baseline_performance_v1/plan.json');old_episodes.update(c['episode_id'] for key in ['development','confirmation'] for c in oldscreen[key]);old_episodes.add(oldscreen['example']['episode_id'])
 used=set(old_episodes);groups={}
 # Select scarce execute/propose categories first, then present in task order.
 order=['execute','propose','approval','retrieve','observe','finish']
 for phase in ['development','confirmation']:
  chosen=[]
  for cat in order:
   for i,r in enumerate(rows):
    if i in old or r['episode_id'] in used or category(label(r))!=cat:continue
    try:
     schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0];view=json.loads(r['messages'][-1]['content'])
     if not {'task_id','expert_results','state_version'}.issubset(view):continue
     # Do not select malformed legacy labels just to force a benchmark answer.
     expected=label(r);Draft202012Validator(schema).validate(expected)
    except Exception:continue
    chosen.append({'train_row0':i,'episode_id':r['episode_id'],'category':cat,'view':view,'schema':schema,'expected':expected,'row_sha256':hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()});used.add(r['episode_id']);break
   else:raise RuntimeError('No unseen episode available for '+phase+'/'+cat)
  groups[phase]=sorted(chosen,key=lambda c:['observe','retrieve','propose','approval','execute','finish'].index(c['category']))
 sources=[Path(__file__),ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'src/industrial_agent/local_sampling.py',ROOT/'src/industrial_agent/coordinator_readiness_20261118.py',ROOT/'src/industrial_agent/current_report_view_20261117.py',ROOT/'src/industrial_agent/normal_prompt_20261117.py']+paths
 plan={'status':'frozen_before_model_calls','arms':ARMS,**groups,'data_sha256':sha(DATA),'source_files':{str(p.resolve()):sha(p) for p in sources},'excluded_prior_rows':sorted(old),'excluded_prior_episode_count':len(old_episodes),'max_4b_calls':36,'max_optional_8b_calls':12,'output_cap':4096,'seed_rule':'73+state_index; same per state across arms; one output only','thinking':True,'external_requests':0,'dispatch':False,'confirmation_rule':'select arm once by schema+field+real delegation validity, then reference route alignment, tie priority native_sample/native_greedy/yarn_sample/yarn_greedy; compare selected vs yarn_greedy on six disjoint confirmation states; no reselection','optional_8b_gate':'4B selected confirmation contract-valid fewer than 6 OR reference-route alignment fewer than 4; diagnostic trigger only, not proof of insufficient capacity. Test native_sample on 6 development+6 confirmation states, no retries.','interpretation':'Reference alignment is diagnostic, reasonable alternatives remain possible. No complete-episode gain or 30% claim.'}
 write(OUT/'plan.json',plan);print(json.dumps({'prepared':True,'disjoint_new_episodes':12,'excluded_prior_episodes':len(old_episodes),'max_local_calls':48},ensure_ascii=False),flush=True)
def run(phase,arm,size,port):
 import httpx
 p=read(OUT/'plan.json')
 for name,h in p['source_files'].items():assert sha(name)==h,name
 assert sha(DATA)==p['data_sha256']
 if size=='8B':assert read(OUT/'selected.json')['optional_8b_gate_triggered'] and arm=='native_sample'
 elif phase=='confirmation':assert arm in {read(OUT/'selected.json')['selected_arm'],'yarn_greedy'}
 prefix=f'{size}_{phase}_{arm}';write(OUT/(prefix+'_started.json'),{'plan_sha256':sha(OUT/'plan.json'),'one_pass_no_retry':True})
 results=[]
 with httpx.Client(trust_env=False,timeout=900) as client:
  health=client.get(f'http://127.0.0.1:{port}/health').json();assert health['model']==f'Qwen3-{size}:base' and health['sampling_version']=='explicit_local_sampling_v1_20261118'
  native=(health.get('context_profile') or {}).get('model_overrides',{}).get('rope_scaling') is None
  assert native==(ARMS[arm]['context']=='native');write(OUT/(prefix+'_health.json'),health)
  for i,c in enumerate(p[phase]):
   request={'model':f'Qwen3-{size}:base','messages':messages(c['view'],c['schema']),'enable_thinking':True,'max_tokens':4096,'seed':73+i,'stream':False,**ARMS[arm]['sampling']}
   name=prefix+f'_{i:02d}';write(OUT/(name+'_request.json'),request)
   response=client.post(f'http://127.0.0.1:{port}/v1/chat/completions',json=request);raw=response.json();write(OUT/(name+'_response.json'),{'status_code':response.status_code,'body':raw});response.raise_for_status()
   choice=raw['choices'][0];value=None;errors=[];valid=False;alignment=False
   try:
    value=json.loads(choice['message']['content']);Draft202012Validator(action_schema(c['schema'])).validate(value);validate_fields(value)
    if value['task_id']!=c['view']['task_id'] or value['state_version']!=c['view']['state_version']:raise ValueError('wrong state identity')
    if value['action']=='delegate_workorder':validate_delegation(c['view'],Action.model_validate(value))
    valid=choice['finish_reason']=='stop' and choice['message'].get('reasoning_complete') is True
    expected=c['expected'];alignment=value['action']==expected['action']
    if value['action']=='delegate_workorder':alignment=alignment and value.get('workorder_intent')==expected.get('workorder_intent') and value.get('proposal_id')==expected.get('proposal_id')
    if value['action']=='request_approval':alignment=alignment and value.get('proposal_id')==expected.get('proposal_id')
   except Exception as e:errors.append({'kind':type(e).__name__,'message':str(e)[:350]})
   sampling=raw['token_provenance']['effective_sampling'];assert sampling['do_sample']==(ARMS[arm]['sampling']['temperature']>0)
   if sampling['do_sample']:assert (sampling['temperature'],sampling['top_p'],sampling['top_k'],sampling['min_p'])==(.6,.95,20,0.)
   r={'model_size':size,'phase':phase,'arm':arm,'category':c['category'],'train_row0':c['train_row0'],'episode_id':c['episode_id'],'actual':value,'contract_valid':valid,'reference_route_alignment':valid and alignment,'errors':errors,'finish_reason':choice['finish_reason'],'usage':raw['usage'],'effective_sampling':sampling,'request_sha256':sha(OUT/(name+'_request.json')),'response_sha256':sha(OUT/(name+'_response.json'))}
   write(OUT/(name+'_result.json'),r);results.append(r);print(json.dumps({k:r[k] for k in ['model_size','phase','arm','category','contract_valid','reference_route_alignment','finish_reason']},ensure_ascii=False),flush=True)
 summary={'model_size':size,'phase':phase,'arm':arm,'n':len(results),'contract_valid':sum(r['contract_valid'] for r in results),'reference_route_alignment':sum(r['reference_route_alignment'] for r in results),'local_tokens':sum(r['usage']['total_tokens'] for r in results),'external_requests':0,'dispatch':False,'episode_success_not_measured':True};write(OUT/(prefix+'_summary.json'),summary);print(json.dumps(summary),flush=True)
def select():
 sums={k:read(OUT/f'4B_development_{k}_summary.json') for k in ARMS};priority=['native_sample','native_greedy','yarn_sample','yarn_greedy'];chosen=max(priority,key=lambda k:(sums[k]['contract_valid'],sums[k]['reference_route_alignment'],-priority.index(k)))
 write(OUT/'development_selection.json',{'selected_arm':chosen,'counts':sums,'confirmation_not_reselected':True});print(chosen)
def finalize():
 sel=read(OUT/'development_selection.json');chosen=sel['selected_arm'];a=read(OUT/f'4B_confirmation_{chosen}_summary.json');b=read(OUT/'4B_confirmation_yarn_greedy_summary.json');gate=a['contract_valid']<6 or a['reference_route_alignment']<4
 write(OUT/'selected.json',{**sel,'confirmation':{'selected':a,'old_inference_settings':b},'optional_8b_gate_triggered':gate,'local_screen_is_not_full_task_evaluation':True});print(json.dumps(read(OUT/'selected.json')),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run','select','finalize']);p.add_argument('--phase',choices=['development','confirmation']);p.add_argument('--arm',choices=list(ARMS));p.add_argument('--size',choices=['4B','8B'],default='4B');p.add_argument('--port',type=int,default=18081);a=p.parse_args()
 {'prepare':prepare,'run':lambda:run(a.phase,a.arm,a.size,a.port),'select':select,'finalize':finalize}[a.mode]()
