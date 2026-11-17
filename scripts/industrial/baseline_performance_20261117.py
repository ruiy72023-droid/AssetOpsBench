"""Bounded local-only candidate screening; never dispatch actions or call experts."""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.current_report_view_20261117 import messages
from jsonschema import Draft202012Validator
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
OUT=BASE/'baseline_performance_v1'
DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):
 with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def label(r):
 a=r['completion'];return json.loads(a) if isinstance(a,str) else a
CATEGORIES=['observe','retrieve','approval','execute','feedback','finish']
def category(a):
 act=a['action']
 if act=='delegate_monitoring':return 'feedback' if any(k in a.get('instruction','').lower() for k in ['verify_feedback','恢复','反馈']) else 'observe'
 return {'delegate_knowledge':'retrieve','request_approval':'approval','finish':'finish'}.get(act,'execute' if act=='delegate_workorder' and a.get('workorder_intent') in ['execute_workorder','execute_control_plan'] else None)
def prepare():
 OUT.mkdir(exist_ok=False)
 rows=[json.loads(l) for l in DATA.read_text().splitlines()]
 old=set()
 def visit(x):
  if isinstance(x,dict):
   if isinstance(x.get('train_row0'),int):old.add(x['train_row0'])
   for v in x.values():visit(v)
  elif isinstance(x,list):
   for v in x:visit(v)
 for name in ['prompt_diagnostic','prompt_diagnostic_v2','coordinator_contract_diagnostic','coordinator_codec_diagnostic']:
  p=BASE/name/'plan.json'
  if p.exists():visit(json.loads(p.read_text()))
 used=set();groups={}
 for split in ['development','confirmation']:
  selected=[]
  for cat in CATEGORIES:
   for i,r in enumerate(rows):
    if i in old or r['episode_id'] in used or category(label(r))!=cat:continue
    try:
     schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0]
     view=json.loads(r['messages'][-1]['content'])
     if 'task_id' not in view or 'expert_results' not in view:continue
    except (KeyError,ValueError,IndexError):continue
    selected.append({'train_row0':i,'episode_id':r['episode_id'],'category':cat,'expected':label(r),'view':view,'schema':schema});used.add(r['episode_id']);break
   else:raise ValueError('No eligible disjoint episode for '+split+'/'+cat)
  groups[split]=selected
 example=None
 for ep in dict.fromkeys(r['episode_id'] for r in rows):
  if ep in used:continue
  rs=[(i,r) for i,r in enumerate(rows) if r['episode_id']==ep];acts=[label(r) for _,r in rs]
  text=json.dumps(acts,ensure_ascii=False)
  if {'approval','execute','feedback','finish'}.issubset({category(a) for a in acts}) and len(text.encode())<=18000:
   example={'episode_id':ep,'rows0':[i for i,_ in rs],'actions':acts};break
 assert example is not None,'Need source-bound complete training decision sequence'
 plan={'status':'frozen_before_local_requests','variants':['current','thinking','example'],**groups,'example':example,
 'data_sha256':sha(DATA),'excluded_prior_row_count':len(old),'max_local_requests':30,'max_tokens_each':4096,
 'temperature':0,'seed':73,'max_context':49152,'remote_calls':0,'dispatch':False,'weights_updated':False,
 'selection_rule':'Development exact reference alignment, then schema validity, then declared order. Confirmation: selected candidate versus current only, no reselection. Strict alignment is diagnostic; reasonable alternatives require later semantic review. No episode-success claim.',
 'source_files':{str(p):sha(p) for p in [Path(__file__),ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'src/industrial_agent/local_thinking.py',ROOT/'src/industrial_agent/normal_prompt_20261117.py']}}
 write(OUT/'plan.json',plan)
 write(OUT/'bottlenecks.json',{'source_reports':['BASELINE_CAUSE_REVIEW_V2_20261117.md','COORDINATOR_IMPROVEMENT_RESULT_20261117.md','TEACHER_FAILURE_REPAIRS_20261117.md'],
 'confirmed_model_behavior':['repeated retrieval after applicable knowledge','draft with execution ID','asking expert for approval','redrafting already approved proposal'],
 'engineering_fixes_separate':['historical/current narrative','business proposal lexical false positive','delegation intent loop counter'],
 'not_proven_causes':['parameter count','task token exhaustion','new data absence in untrained base'],
 'next_evidence_needed':'real 4B full episodes under fixed experts; scripted completion is not sufficient'})
 print({'prepared':True,'excluded_rows':len(old),'example_episode':example['episode_id']},flush=True)
def run():
 import httpx
 p=json.loads((OUT/'plan.json').read_text())
 for name,h in p['source_files'].items():assert sha(name)==h,name
 assert sha(DATA)==p['data_sha256']
 write(OUT/'started.json',{'plan_sha256':sha(OUT/'plan.json'),'remote_calls':0})
 results=[]
 with httpx.Client(trust_env=False,timeout=900) as client:
  health=client.get('http://127.0.0.1:18081/health').json();assert health['model']=='Qwen3-4B:base' and health['thinking_request_option_supported'];write(OUT/'health.json',health)
  def execute(split,variants):
   for i,c in enumerate(p[split]):
    for variant in variants:
     m=messages(c['view'],c['schema'])
     if variant=='example':m[0]['content']+='\n以下为另一训练episode的完整决策序列，仅示范流程衔接。所有ID、参数与指令均属于示例，必须依据当前真实状态重新选择，不能复制。示例省略环境回执，不是当前事实：'+json.dumps(p['example']['actions'],ensure_ascii=False)
     req={'model':'Qwen3-4B:base','messages':m,'max_tokens':4096,'temperature':0,'seed':73,'stream':False,'enable_thinking':variant=='thinking'}
     prefix=OUT/f'{split}_{i:02d}_{variant}'
     write(Path(str(prefix)+'_request.json'),req)
     response=client.post('http://127.0.0.1:18081/v1/chat/completions',json=req)
     write(Path(str(prefix)+'_response.json'),{'status_code':response.status_code,'body':response.json()});response.raise_for_status();raw=response.json();choice=raw['choices'][0]
     actual=None;error=None;valid=False;match=False
     try:
      actual=json.loads(choice['message']['content']);valid=not list(Draft202012Validator(c['schema']).iter_errors(actual));e=c['expected'];match=actual['action']==e['action']
      if e['action'] in ['delegate_workorder','request_approval']:match=match and actual.get('proposal_id')==e.get('proposal_id')
      if e['action']=='delegate_workorder':match=match and actual.get('workorder_intent')==e.get('workorder_intent') and not actual.get('operation_id')
      if c['category']=='feedback':match=match and category(actual)=='feedback'
      match=match and valid and choice['finish_reason']=='stop'
     except (ValueError,KeyError,TypeError) as ex:error=str(ex)
     r={'split':split,'category':c['category'],'episode_id':c['episode_id'],'variant':variant,'actual':actual,'expected':c['expected'],'schema_valid':valid,'reference_alignment':match,'error':error,'finish_reason':choice['finish_reason'],'usage':raw['usage'],'reasoning_complete':choice['message'].get('reasoning_complete')}
     write(Path(str(prefix)+'_result.json'),r);results.append(r);print(json.dumps({k:r[k] for k in ['split','category','variant','reference_alignment','finish_reason']},ensure_ascii=False),flush=True)
  execute('development',p['variants'])
  def counts(split,v):
   rs=[r for r in results if r['split']==split and r['variant']==v];return {'alignment':sum(r['reference_alignment'] for r in rs),'schema_valid':sum(r['schema_valid'] for r in rs),'n':len(rs)}
  candidate=max(['thinking','example'],key=lambda v:(counts('development',v)['alignment'],counts('development',v)['schema_valid'],-p['variants'].index(v)))
  write(OUT/'selected_before_confirmation.json',{'candidate':candidate,'counts':{v:counts('development',v) for v in p['variants']}})
  execute('confirmation',['current',candidate])
 summary={'status':'local_screen_complete_not_episode_validation','selected_candidate':candidate,'development':{v:counts('development',v) for v in p['variants']},'confirmation':{v:counts('confirmation',v) for v in ['current',candidate]},'local_requests':len(results),'tokens':sum(r['usage']['total_tokens'] for r in results),'external_calls':0,'dispatched_actions':0,'weights_updated':False,'episode_gain_proven':False}
 write(OUT/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','run']);a=parser.parse_args();prepare() if a.mode=='prepare' else run()
