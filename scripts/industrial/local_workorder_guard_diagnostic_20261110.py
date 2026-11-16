"""Local replay of saved states with updated action contract; never dispatch."""
import copy,hashlib,json,sys,time
from pathlib import Path
import httpx,jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'scripts/industrial'))
import local_approval_states_diagnostic_20261110 as prior
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.methods import Methods
from industrial_agent.decision_contract import approval_options,coordinator_action_schema
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.training.provenance import policy_version
from industrial_agent.contract_probe import sha
OUT=ROOT/'artifacts/industrial/local_workorder_guard_diagnostic_20261110'
OLD='Use monitoring for actual observations, knowledge for manuals/candidates, workorder for draft/proposal/approved execution. Never invent evidence or execute a write directly. Expert evidence IDs must be real.'
NEW=OLD+' For delegate_workorder choose workorder_intent read_or_propose, execute_workorder, or execute_control_plan. Execution requires the exact current approved proposal_id (literal control_plan for a control plan); read_or_propose cannot execute or approve.'

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def request(messages):
 mm=copy.deepcopy(messages);state=json.loads(mm[1]['content']);assert approval_options(state)==state['approval_options'];prompt=mm[0]['content'];assert prompt.count(OLD)==1;prompt=prompt.replace(OLD,NEW,1);marker=' Schema: ';pos=prompt.find(marker);assert pos>=0;offset=pos+len(marker);_,end=json.JSONDecoder().raw_decode(prompt[offset:]);methods=Methods(**state['method_configuration']);schema=coordinator_action_schema(methods.action_schema(Action.model_json_schema()),state['approval_options']);mm[0]['content']=prompt[:offset]+json.dumps(schema)+prompt[offset+end:]
 return {'model':'Qwen3-1.7B:base','messages':mm,'max_tokens':512,'temperature':0,'stream':False,'response_format':{'type':'json_object'}}

def inspect(data,body):
 state=json.loads(body['messages'][1]['content']);out={'structure_valid':False,'guard':'not_reached','errors':[],'action':None,'finish_reason':data['choices'][0]['finish_reason'],'usage':data['usage']}
 if out['finish_reason']!='stop':out['errors'].append('non_stop_finish');return out
 try:
  text=body['messages'][0]['content'];pos=text.index(' Schema: ')+len(' Schema: ');schema,_=json.JSONDecoder().raw_decode(text[pos:]);raw=parse_json(data['choices'][0]['message']['content']);a=Action.model_validate(raw);jsonschema.validate(raw,schema)
  if a.task_id!=state['task_id'] or a.state_version!=state['state_version']:raise ValueError('identity mismatch')
  out['structure_valid']=True;out['action']=a.model_dump()
 except Exception as e:out['errors'].append(type(e).__name__+': '+str(e)[:400]);return out
 try:
  if a.action=='delegate_workorder':validate_delegation(state,a);out['guard']='passed_workorder_delegation'
  elif a.action=='request_approval':
   options=approval_options(state);matches=[o for o in options if o['proposal_id']==a.proposal_id and o['status']=='ready_for_approval']
   if len(matches)!=1:raise ValueError('no exact ready approval target')
   out['guard']='passed_request_approval_target_only'
  else:out['guard']='not_applicable_other_action'
 except Exception as e:out['guard']='rejected';out['errors'].append(type(e).__name__+': '+str(e)[:400])
 return out

def main():
 plan=json.loads((OUT/'plan.json').read_text());assert sha(plan)==json.loads((OUT/'authorization.json').read_text())['plan_sha256'] and plan['runner_sha256']==digest(__file__);assert not (OUT/'started.json').exists();cases=prior.saved()
 for name in prior.ORDER:assert cases[name]['source_sha256']==plan['cases'][name]['source_sha256'] and sha(request(cases[name]['messages']))==plan['cases'][name]['request_sha256']
 with httpx.Client(timeout=300,trust_env=False,follow_redirects=False) as c:
  h=c.get('http://127.0.0.1:18083/health');h.raise_for_status();v=h.json();assert v['ready'] is True and v['model']=='Qwen3-1.7B:base' and v['context']==49152 and v['policy_version']==policy_version();(OUT/'started.json').write_text(json.dumps({'plan_sha256':sha(plan),'local_only':True,'remote_api':False})+'\n');rows=[]
  for name in prior.ORDER:
   b=request(cases[name]['messages']);start=time.monotonic();resp=c.post('http://127.0.0.1:18083/v1/chat/completions',json=b);resp.raise_for_status();assert sha(json.loads(resp.request.content))==sha(b);raw=resp.content;data=resp.json();assert data['model']=='Qwen3-1.7B:base';result=inspect(data,b);result.update(case=name,seconds=time.monotonic()-start,request_sha256=sha(b),response_sha256=hashlib.sha256(raw).hexdigest());(OUT/(name+'_response.json')).write_bytes(raw);rows.append(result);print(json.dumps({'case':name,'structure_valid':result['structure_valid'],'guard':result['guard'],'action':result['action']['action'] if result['action'] else None,'errors':result['errors']},ensure_ascii=False),flush=True)
 (OUT/'summary.json').write_text(json.dumps({'scope':'5 saved states with new action schema, local only, no action dispatch','results':rows,'remote_requests':0,'whole_task_run':False},ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
