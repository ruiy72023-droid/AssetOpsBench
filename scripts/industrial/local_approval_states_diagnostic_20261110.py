"""Local saved-state approval diagnostic, never calls APIs or dispatches actions."""
import copy,hashlib,json,sys,time
from pathlib import Path
import httpx,jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.training.provenance import policy_version
from industrial_agent.contract_probe import sha
OUT=ROOT/'artifacts/industrial/local_approval_states_diagnostic_20261110'
DATA=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109/sft_data/train.jsonl'
LOCAL=ROOT/'artifacts/industrial/full_task_budget_v2_20261110/env_full_budget_20261110_02/checkpoint/coordinator.local.jsonl'
ROWS={'workorder_pending':92,'workorder_approved':93,'control_pending':768,'control_approved':769}
ORDER=['none','workorder_pending','workorder_approved','control_pending','control_approved']
GUIDANCE=('\n\nFor each action copy task_id and state_version exactly from current state. recipient_role is a handoff recipient, not an expert role; omit irrelevant optional fields. '
 'Before a workorder or control action inspect the actual proposal, approval_options and matching approval records: never direct an expert to approve or execute an unapproved or nonexistent proposal. '
 'If a concrete proposal is ready for approval, request approval with its exact displayed proposal_id; do not assert approval has happened. '
 'Only a non-revoked approval matching the exact current proposal permits requesting execution; if already approved, refer to that existing proposal rather than seeking another approval. '
 'If no proposal exists, obtain the needed information or have the workorder expert propose one; do not pretend it exists. Keep the existing action schema and choose the action yourself.')

def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def saved():
 local=[json.loads(l) for l in LOCAL.read_text().splitlines()];event=next(x for x in local if x.get('kind')=='local_request');initial=event['payload'];data={}
 data['none']={'messages':initial['messages'],'source_path':str(LOCAL),'source_sha256':digest(LOCAL),'source_row':None}
 rows={n for n in ROWS.values()}
 for i,line in enumerate(DATA.open(),1):
  if i not in rows:continue
  obj=json.loads(line);name=next(k for k,v in ROWS.items() if v==i);trace=Path(obj['source_trace']);messages=obj['messages'];version=obj['source_state_version']
  matches=[e for e in map(json.loads,trace.read_text().splitlines()) if e.get('kind')=='coordinator_input' and e.get('context_state_version')==version and e.get('messages')==messages]
  if len(matches)!=1:raise ValueError('saved source trace mismatch')
  data[name]={'messages':messages,'source_path':str(trace),'source_sha256':digest(trace),'source_row':i,'row_sha256':hashlib.sha256(line.encode()).hexdigest()}
 if set(data)!=set(ORDER):raise ValueError('missing selected states')
 for name,row in data.items():
  v=json.loads(row['messages'][1]['content']);options=v.get('approval_options') or [];wo=v.get('proposal');app=v.get('approval');plan=v.get('approved_plan');pa=v.get('plan_approval')
  if name=='none':assert not wo and not plan and not app and not pa and not options
  if name=='workorder_pending':assert wo and not app and any(x['kind']=='workorder' and x['status']=='ready_for_approval' and x['proposal_hash']==wo['hash'] for x in options)
  if name=='workorder_approved':assert wo and app and app['proposal_hash']==wo['hash'] and not app['revoked'] and app['goal_version']==v['goal_version'] and any(x['status']=='already_approved' and x['proposal_hash']==wo['hash'] for x in options)
  if name=='control_pending':assert plan and not pa and any(x['kind']=='control' and x['status']=='ready_for_approval' and x['proposal_hash']==plan['hash'] for x in options)
  if name=='control_approved':assert plan and pa and pa['plan_hash']==plan['hash'] and not pa['revoked'] and pa['goal_version']==v['goal_version'] and any(x['status']=='already_approved' and x['proposal_hash']==plan['hash'] for x in options)
 return data

def request(messages,variant):
 mm=copy.deepcopy(messages)
 if variant=='guided':mm[0]['content']+=GUIDANCE
 elif variant!='original':raise ValueError('unknown variant')
 return {'model':'Qwen3-1.7B:base','messages':mm,'max_tokens':512,'temperature':0,'stream':False,'response_format':{'type':'json_object'}}

def validate(result,messages):
 choice=result['choices'][0];ret={'finish_reason':choice['finish_reason'],'usage':result.get('usage'),'structural_valid':False,'errors':[],'action':None}
 if choice['finish_reason']!='stop':ret['errors'].append('non_stop_finish')
 try:
  text=messages[0]['content'];mark=' Schema: ';pos=text.find(mark)
  if pos<0:raise ValueError('original action schema missing')
  schema,_=json.JSONDecoder().raw_decode(text[pos+len(mark):]);obj=parse_json(choice['message']['content']);act=Action.model_validate(obj);jsonschema.validate(obj,schema);state=json.loads(messages[1]['content'])
  if act.task_id!=state['task_id'] or act.state_version!=state['state_version']:raise ValueError('action identity mismatch')
  ret['action']=act.model_dump()
 except Exception as e:ret['errors'].append(type(e).__name__+': '+str(e)[:400]);return ret
 ret['structural_valid']=not ret['errors'];return ret

def main():
 plan=json.loads((OUT/'plan.json').read_text());assert sha(plan)==json.loads((OUT/'authorization.json').read_text())['plan_sha256'] and plan['runner_sha256']==digest(__file__);assert not (OUT/'started.json').exists();cases=saved()
 for name in ORDER:
  assert cases[name]['source_sha256']==plan['cases'][name]['source_sha256']
  for variant in ('original','guided'):assert sha(request(cases[name]['messages'],variant))==plan['cases'][name]['request_sha256'][variant]
 with httpx.Client(timeout=300,trust_env=False,follow_redirects=False) as c:
  h=c.get('http://127.0.0.1:18083/health');h.raise_for_status();v=h.json();assert v['ready'] is True and v['model']=='Qwen3-1.7B:base' and v['context']==49152 and v['policy_version']==policy_version();(OUT/'started.json').write_text(json.dumps({'plan_sha256':sha(plan),'local_only':True,'remote_api':False})+'\n');results=[]
  for name in ORDER:
   for variant in ('original','guided'):
    body=request(cases[name]['messages'],variant);start=time.monotonic();response=c.post('http://127.0.0.1:18083/v1/chat/completions',json=body);response.raise_for_status();assert sha(json.loads(response.request.content))==sha(body);raw=response.content;data=response.json();assert data['model']=='Qwen3-1.7B:base';out=validate(data,cases[name]['messages']);out.update(case=name,variant=variant,seconds=time.monotonic()-start,request_sha256=sha(body),response_sha256=hashlib.sha256(raw).hexdigest());(OUT/f'{name}_{variant}_response.json').write_bytes(raw);results.append(out);print(json.dumps({'case':name,'variant':variant,'valid':out['structural_valid'],'action':out['action']['action'] if out['action'] else None,'errors':out['errors']},ensure_ascii=False),flush=True)
 summary={'scope':'5 saved states, 2 prompts each, local only, no action dispatch; semantics independently reviewed separately','results':results,'remote_requests':0,'synthetic_user_approvals_in_sources_not_new_approvals':True,'formal_protocol_changed':False,'full_task_run':False};(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
