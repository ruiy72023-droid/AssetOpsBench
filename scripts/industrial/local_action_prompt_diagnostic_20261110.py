"""Local-only replay of one recorded coordinator input; never dispatch actions."""
import copy,hashlib,json,os,sys,time
from pathlib import Path
import httpx,jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.training.provenance import policy_version
from industrial_agent.contract_probe import sha
OUT=ROOT/'artifacts/industrial/local_action_prompt_diagnostic_20261110'
SOURCE=ROOT/'artifacts/industrial/full_task_budget_v2_20261110/env_full_budget_20261110_02/checkpoint/coordinator.local.jsonl'
ORDER=['original','clear','clear','original','original','clear']

def recorded():
 events=[json.loads(l) for l in SOURCE.read_text().splitlines()];requests=[x['payload'] for x in events if x.get('kind')=='local_request'];assert len(requests)==1
 body=requests[0];assert body['model']=='Qwen3-1.7B:base' and body['temperature']==0 and body['max_tokens']==512 and len(body['messages'])==2
 return body

def action_schema(body):
 text=body['messages'][0]['content'];mark=' Schema: ';pos=text.find(mark)
 if pos<0:raise ValueError('recorded action schema missing')
 schema,_=json.JSONDecoder().raw_decode(text[pos+len(mark):]);return schema

def variants(body):
 user=json.loads(body['messages'][1]['content']);assert user['task_id']=='task' and user['state_version']==2
 out=copy.deepcopy(body)
 out['messages'][0]['content'] += ('\n\nFor this exact decision, every JSON action MUST include task_id copied exactly from the current state and state_version copied exactly from the current state. '
  'Use task_id="task" and state_version=2. For delegate actions, omit recipient_role: it is for handoff recipients and is not an expert name. '
  'All fields still must obey the existing schema; omit optional fields that do not apply. Choose the action yourself using the unchanged state.')
 assert out['messages'][1]==body['messages'][1] and all(out.get(k)==v for k,v in body.items() if k!='messages')
 return {'original':body,'clear':out}

def inspect(data,schema):
 choice=data['choices'][0];content=choice['message'].get('content');result={'finish_reason':choice.get('finish_reason'),'usage':data.get('usage'),'valid':False,'errors':[],'action':None}
 if choice.get('finish_reason')!='stop':result['errors'].append('non_stop_finish')
 try:
  parsed=parse_json(content);action=Action.model_validate(parsed);jsonschema.validate(parsed,schema);result['action']=action.action
 except Exception as e:
  result['errors'].append(type(e).__name__+': '+str(e)[:450]);return result
 result['valid']=not result['errors'];return result

def main():
 plan=json.loads((OUT/'plan.json').read_text());assert sha(plan)==json.loads((OUT/'authorization.json').read_text())['plan_sha256'];assert plan['source_sha256']==hashlib.sha256(SOURCE.read_bytes()).hexdigest();assert plan['runner_sha256']==hashlib.sha256(Path(__file__).read_bytes()).hexdigest();assert not (OUT/'started.json').exists()
 body=recorded();by=variants(body);schema=action_schema(body);assert [sha(by[x]) for x in ('original','clear')]==plan['body_sha256']
 with httpx.Client(timeout=300,trust_env=False,follow_redirects=False) as client:
  health=client.get('http://127.0.0.1:18083/health');health.raise_for_status();h=health.json()
  assert h['ready'] is True and h['model']=='Qwen3-1.7B:base' and h['context']==49152 and h['policy_version']==policy_version()
  (OUT/'started.json').write_text(json.dumps({'plan_sha256':sha(plan),'local_only':True,'remote_api':False})+'\n')
  results=[]
  for i,group in enumerate(ORDER,1):
   start=time.monotonic();response=client.post('http://127.0.0.1:18083/v1/chat/completions',json=by[group]);response.raise_for_status();assert sha(json.loads(response.request.content))==sha(by[group]);raw=response.content;data=response.json();assert data['model']=='Qwen3-1.7B:base'
   result=inspect(data,schema);result.update(index=i,group=group,seconds=time.monotonic()-start,body_sha256=sha(by[group]),raw_response_sha256=hashlib.sha256(raw).hexdigest());(OUT/f'response_{i:02d}_{group}.json').write_bytes(raw);results.append(result);print(json.dumps({'index':i,'group':group,'valid':result['valid'],'action':result['action'],'errors':result['errors']},ensure_ascii=False),flush=True)
 summary={'scope':'same recorded decision state, local model only, actions never dispatched','results':results,'groups':{g:{'total':sum(x['group']==g for x in results),'valid':sum(x['group']==g and x['valid'] for x in results)} for g in ('original','clear')},'greedy_repeats_are_not_independent':True,'remote_requests':0,'formal_protocol_changed':False,'old_failure_preserved':True,'base_vs_8b_not_measured':True};(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
