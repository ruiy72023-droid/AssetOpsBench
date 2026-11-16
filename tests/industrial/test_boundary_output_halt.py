import hashlib
import json
import sqlite3
from pathlib import Path
import pytest
from industrial_agent.boundary_output_halt import verify

BASE=Path(__file__).resolve().parents[2]/'artifacts/industrial/control_boundary_recollection_20261111/glm_mismatched_pilot_20261113'
RID='f38565cc41a84a9d86ab90c3a3b4192b'

@pytest.mark.parametrize('change',['none','unknown_usage','wrong_total','below_cap','content'])
def test_actual_2048_coordinator_length_requires_exact_settled_usage(tmp_path,change):
 rid='c602fe31e5574525b44b5bc2d28816c5'
 source=BASE.parents[1]/'common_budget_calibration_v8_20261113/case_04'/(rid+'_response.json')
 raw=json.loads(source.read_text());assert raw['data']['usage']['total_tokens']==8090
 if change=='below_cap':raw['data']['usage']['completion_tokens']-=1;raw['data']['usage']['total_tokens']-=1
 if change=='content':raw['data']['choices'][0]['message']['content']='{}'
 response=tmp_path/'response.json';response.write_text(json.dumps(raw))
 reserved={'purpose':'bounded_boundary_budget_pilot','reservation_id':rid,'batch':'batch','max_output_tokens':2048,'reserved_tokens':40000}
 settled={'reservation_id':rid,'batch':'batch','reported_tokens':raw['data']['usage']['total_tokens'],'http_status':200,'halt_reason':'IncompleteResponseError'}
 if change=='wrong_total':settled['reported_tokens']-=1
 files=[response]
 for event,data in [('reserved',reserved),('settled',settled)]:
  p=tmp_path/(rid+'_'+event+'.json');p.write_text(json.dumps(data));files.append(p)
 proof={'reservation_id':rid,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 with sqlite3.connect(':memory:') as db:
  db.execute('create table reservations(id,batch,reserved,actual,status)')
  db.execute('insert into reservations values(?,?,?,?,?)',(rid,'batch',40000,None if change=='unknown_usage' else settled['reported_tokens'],'http_200'))
  assert verify(db,{'receipt_directory':str(tmp_path),'batch_id':'batch'},proof)==(change=='none')

@pytest.mark.parametrize('change',['none','unknown_usage','tool_call','wrong_model','wrong_finish','hash_tamper'])
def test_only_known_empty_capped_response_can_resolve(tmp_path,change):
 raw=json.loads((BASE/(RID+'_response.json')).read_text())
 if change=='tool_call':raw['data']['choices'][0]['message']['tool_calls']=[{'id':'unexpected'}]
 if change=='wrong_model':raw['data']['model']='another_model'
 if change=='wrong_finish':raw['data']['choices'][0]['finish_reason']='stop'
 response=tmp_path/'response.json';response.write_text(json.dumps(raw))
 reserved={'purpose':'bounded_boundary_budget_pilot','reservation_id':RID,'batch':'batch','max_output_tokens':512,'reserved_tokens':21632}
 settled={'reservation_id':RID,'batch':'batch','reported_tokens':5861,'http_status':200,'halt_reason':'IncompleteResponseError'}
 for event,data in [('reserved',reserved),('settled',settled)]:
  (tmp_path/(RID+'_'+event+'.json')).write_text(json.dumps(data))
 files=[response,tmp_path/(RID+'_reserved.json'),tmp_path/(RID+'_settled.json')]
 proof={'reservation_id':RID,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 if change=='hash_tamper':response.write_text('{}')
 with sqlite3.connect(':memory:') as db:
  db.execute('create table reservations(id,batch,reserved,actual,status)')
  db.execute('insert into reservations values(?,?,?,?,?)',(RID,'batch',21632,None if change=='unknown_usage' else 5861,'http_200'))
  assert verify(db,{'receipt_directory':str(tmp_path),'batch_id':'batch'},proof)==(change=='none')

@pytest.mark.parametrize('change',['none','complete_arguments','below_cap','unknown_usage'])
@pytest.mark.parametrize('cap',[2048,4096])
def test_capped_malformed_tool_requires_known_usage(tmp_path,change,cap):
 rid='8ba299244eb9490b87fb54ea100eb8c1'
 source=BASE.parent/'glm_approved_9_v6b_20261113'/(rid+'_response.json')
 raw=json.loads(source.read_text())
 raw['data']['usage']['completion_tokens']=cap
 raw['data']['usage']['total_tokens']=raw['data']['usage']['prompt_tokens']+cap
 if change=='complete_arguments':
  for tool in raw['data']['choices'][0]['message']['tool_calls']:tool['function']['arguments']='{}'
 if change=='below_cap':
  raw['data']['usage']['completion_tokens']=cap-1
  raw['data']['usage']['total_tokens']=raw['data']['usage']['prompt_tokens']+cap-1
 response=tmp_path/'response.json';response.write_text(json.dumps(raw))
 reserved={'purpose':'bounded_boundary_budget_pilot','reservation_id':rid,'batch':'batch','max_output_tokens':cap,'reserved_tokens':40000}
 settled={'reservation_id':rid,'batch':'batch','reported_tokens':raw['data']['usage']['total_tokens'],'http_status':200,'halt_reason':'JSONDecodeError'}
 files=[response]
 for event,data in [('reserved',reserved),('settled',settled)]:
  p=tmp_path/(rid+'_'+event+'.json');p.write_text(json.dumps(data));files.append(p)
 proof={'reservation_id':rid,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 with sqlite3.connect(':memory:') as db:
  db.execute('create table reservations(id,batch,reserved,actual,status)')
  db.execute('insert into reservations values(?,?,?,?,?)',(rid,'batch',40000,None if change=='unknown_usage' else settled['reported_tokens'],'http_200'))
  assert verify(db,{'receipt_directory':str(tmp_path),'batch_id':'batch'},proof)==(change=='none')

@pytest.mark.parametrize('change',['none','unknown_usage','wrong_total','below_cap','content'])
def test_actual_4096_coordinator_length_requires_exact_settled_usage(tmp_path,change):
 rid='bcd0f32340574cd79983350d2d4cb889'
 source=BASE.parents[1]/'common_budget_calibration_v10_20261113/case_04'/(rid+'_response.json')
 raw=json.loads(source.read_text());assert raw['data']['usage']['total_tokens']==13712
 if change=='below_cap':raw['data']['usage']['completion_tokens']-=1;raw['data']['usage']['total_tokens']-=1
 if change=='content':raw['data']['choices'][0]['message']['content']='{}'
 response=tmp_path/'response.json';response.write_text(json.dumps(raw))
 reserved={'purpose':'bounded_boundary_budget_pilot','reservation_id':rid,'batch':'batch','max_output_tokens':4096,'reserved_tokens':40000}
 settled={'reservation_id':rid,'batch':'batch','reported_tokens':raw['data']['usage']['total_tokens'],'http_status':200,'halt_reason':'IncompleteResponseError'}
 if change=='wrong_total':settled['reported_tokens']-=1
 files=[response]
 for event,data in [('reserved',reserved),('settled',settled)]:
  p=tmp_path/(rid+'_'+event+'.json');p.write_text(json.dumps(data));files.append(p)
 proof={'reservation_id':rid,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
 with sqlite3.connect(':memory:') as db:
  db.execute('create table reservations(id,batch,reserved,actual,status)')
  db.execute('insert into reservations values(?,?,?,?,?)',(rid,'batch',40000,None if change=='unknown_usage' else settled['reported_tokens'],'http_200'))
  assert verify(db,{'receipt_directory':str(tmp_path),'batch_id':'batch'},proof)==(change=='none')

