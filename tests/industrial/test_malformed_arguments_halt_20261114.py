import hashlib,json,sqlite3
from pathlib import Path
import pytest
from industrial_agent.boundary_output_halt import verify

ROOT=Path(__file__).resolve().parents[2]
RID='18c8ac4aa2f449b4b106eaf4952935b0'
SOURCE=ROOT/'artifacts/industrial/data_diversity_revision_20261113/teacher_pilot_v4_20261114/case_01'/(RID+'_response.json')


@pytest.mark.parametrize('change',['none','no_explicit_kind','unknown_usage','wrong_usage','valid_arguments','wrong_model','wrong_finish','bad_hash','http_error'])
def test_known_nontruncated_malformed_response_is_independently_verified(tmp_path,change):
    raw=json.loads(SOURCE.read_text())
    if change=='valid_arguments':raw['data']['choices'][0]['message']['tool_calls'][0]['function']['arguments']='{}'
    if change=='wrong_model':raw['data']['model']='another-model'
    if change=='wrong_finish':raw['data']['choices'][0]['finish_reason']='length'
    response=tmp_path/'response.json';response.write_text(json.dumps(raw))
    reserved={'purpose':'bounded_boundary_budget_pilot','reservation_id':RID,'batch':'b','max_output_tokens':8192,'reserved_tokens':30000}
    settled={'reservation_id':RID,'batch':'b','reported_tokens':11215 if change!='wrong_usage' else 11214,'http_status':200 if change!='http_error' else 429,'halt_reason':'JSONDecodeError'}
    files=[response]
    for event,data in [('reserved',reserved),('settled',settled)]:
        p=tmp_path/(RID+'_'+event+'.json');p.write_text(json.dumps(data));files.append(p)
    proof={'failure_kind':'known_malformed_arguments_8192_v1','reservation_id':RID,'response_path':str(response),'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    if change=='no_explicit_kind':proof.pop('failure_kind')
    if change=='bad_hash':response.write_text('{}')
    with sqlite3.connect(':memory:') as db:
        db.execute('create table reservations(id,batch,reserved,actual,status)')
        db.execute('insert into reservations values(?,?,?,?,?)',(RID,'b',30000,None if change=='unknown_usage' else settled['reported_tokens'],'http_200'))
        assert verify(db,{'receipt_directory':str(tmp_path),'batch_id':'b'},proof)==(change=='none')
