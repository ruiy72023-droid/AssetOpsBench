"""Evidence-bound verification of the one stopped knowledge roundtrip."""
import base64, hashlib, json
from pathlib import Path
from .contract_probe import sha

RID='ae05376891d4442fabb2e2311b58bfdb'
PLAN='4822e874d63134e393af6029264f5b662b32f6f007cede0282febb688250d56f'
RAW='7cf426512b2c6704df0b5dbf69f10482b3be06211b35293d61b39a6d69400b95'

def verify(db,cfg,proof):
 try:
  if (proof['reservation_id'],proof['plan_sha256'],proof['raw_response_sha256']) != (RID,PLAN,RAW):return False
  blobs={k:Path(proof[k+'_path']).read_bytes() for k in ('reserved','settled','response','trace','terminal')}
  if any(hashlib.sha256(v).hexdigest()!=proof[k+'_sha256'] for k,v in blobs.items()):return False
  reserve,settled,response=(json.loads(blobs[k]) for k in ('reserved','settled','response'))
  raw=base64.b64decode(response['raw_response_base64'],validate=True);data=json.loads(raw)
  if hashlib.sha256(raw).hexdigest()!=RAW or data!=response['data'] or response['reservation_id']!=RID or response['case_id']!='knowledge_3' or data['model']!='glm-5.3-flash':return False
  event=next(e for e in map(json.loads,blobs['trace'].splitlines()) if e.get('kind')=='request' and e.get('reservation_id')==RID)
  if sha(event['payload'])!=response['body_sha256'] or event['payload']['max_tokens']!=4096:return False
  u=data['usage'];choice=data['choices'][0];calls=choice['message']['tool_calls']
  if (u['prompt_tokens'],u['completion_tokens'],u['total_tokens'])!=(12804,4096,16900) or choice['finish_reason']!='tool_calls' or len(calls)!=1 or calls[0]['function']['name']!='submit_expert_result':return False
  try:json.loads(calls[0]['function']['arguments']);return False
  except json.JSONDecodeError:pass
  t=json.loads(blobs['terminal'])
  if t['plan_sha256']!=PLAN or t['error']['kind']!='JSONDecodeError' or t['envelope_released'] is not False:return False
  if db.execute('select batch,reserved,actual,status from reservations where id=?',(RID,)).fetchone()!=(cfg['batch_id'],49483,16900,'http_200'):return False
  if db.execute('select case_id from contract_probe_attempts where plan=? and reservation_id=?',(PLAN,RID)).fetchone()!=('knowledge_3',):return False
  return (reserve['reservation_id']==RID and reserve['reserved_tokens']==49483 and reserve['max_output_tokens']==4096 and reserve['batch']==cfg['batch_id'] and settled['reservation_id']==RID and settled['batch']==cfg['batch_id'] and settled['http_status']==200 and settled['reported_tokens']==16900 and settled['halt_reason']=='JSONDecodeError')
 except (KeyError,TypeError,ValueError,OSError,StopIteration,AttributeError):return False
