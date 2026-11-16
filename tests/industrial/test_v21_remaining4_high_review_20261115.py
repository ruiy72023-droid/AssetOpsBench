"""Offline exact-body review adapter checks; never sends network requests."""
import json
import socket
import sys
import time
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/industrial'))
import run_v21_remaining4_high_review_20261115 as r


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args,**kwargs):raise AssertionError('network forbidden')
    monkeypatch.setattr(socket.socket,'connect',deny)
    monkeypatch.setattr(socket,'create_connection',deny)


def put(path,value):path.write_text(json.dumps(value))


def setup(tmp_path,monkeypatch):
    plan={'data_sha256':'data-hash','cases':[{'case_id':'review_001'}]}
    monkeypatch.setattr(r,'check',lambda out:plan)
    put(tmp_path/'manifest.json',{'synthetic':'test-only'})
    grant={'schema':'v21_remaining4_deepseek_high_grant_v1','approved':True,'operation_id':r.ID,
        'manifest_sha256':r.sha(tmp_path/'manifest.json'),'endpoint':r.ENDPOINT,'model':'deepseek-flash',
        'calls':1,'data_sha256':'data-hash','expires_unix':time.time()+60,'user_instruction_reference':'synthetic offline test'}
    return plan,grant


def test_missing_grant_before_any_request(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    with pytest.raises(r.teacher.pilot.SpendingBlocked,match='approval missing'):
        r.execute(tmp_path,tmp_path/'absent.json')
    assert not (tmp_path/'execution_started.json').exists()


@pytest.mark.parametrize('field,value',[('approved',False),('operation_id','old-operation'),('manifest_sha256','tamper'),
    ('endpoint','https://other.invalid'),('model','glm-5.3'),('calls',2),('data_sha256','different'),('expires_unix',0),('user_instruction_reference','')])
def test_wrong_review_grant_rejected(tmp_path,monkeypatch,field,value):
    _,grant=setup(tmp_path,monkeypatch);grant[field]=value
    put(tmp_path/'grant.json',grant)
    with pytest.raises(r.teacher.pilot.SpendingBlocked):r.grant_check(tmp_path,tmp_path/'grant.json')


def test_valid_exact_grant_and_tamper(tmp_path,monkeypatch):
    plan,grant=setup(tmp_path,monkeypatch);put(tmp_path/'grant.json',grant)
    assert r.grant_check(tmp_path,tmp_path/'grant.json')==plan
    put(tmp_path/'manifest.json',{'synthetic':'changed'})
    with pytest.raises(r.teacher.pilot.SpendingBlocked):r.grant_check(tmp_path,tmp_path/'grant.json')


@pytest.mark.parametrize('marker',['OPERATION_CLOSED.json','STOP_REQUESTED.json'])
def test_review_closed_stop(tmp_path,marker):
    put(tmp_path/'plan.json',{'cases':[]})
    put(tmp_path/'manifest.json',{'operation_id':r.ID,'files':{}})
    put(tmp_path/marker,{})
    with pytest.raises(r.teacher.pilot.SpendingBlocked):r.check(tmp_path)


def test_review_source_mutation(tmp_path):
    source=tmp_path/'source.json';put(source,{'before':True})
    put(tmp_path/'manifest.json',{'operation_id':r.ID,'files':{str(source):r.sha(source)}})
    put(source,{'after':True})
    with pytest.raises(r.teacher.pilot.SpendingBlocked,match='frozen input changed'):r.check(tmp_path)


@pytest.mark.parametrize('incomplete',[False,True])
def test_execute_exact_bodies_once_and_stop_on_incomplete(tmp_path,monkeypatch,incomplete):
    cases=[]
    for i in range(2):
        body={'model':'deepseek-flash','messages':[{'role':'user','content':'synthetic'}],'stream':False,'max_tokens':8192}
        cases.append({'case_id':'review_'+str(i),'rows':[i],'body':body,'body_sha256':r.value_sha(body),'input_bytes':100,'expected_calibration':None})
    plan={'cases':cases,'data_sha256':'test-data'}
    monkeypatch.setattr(r,'grant_check',lambda out,path:plan)
    put(tmp_path/'review_control.json',{})
    calls=[];settlements=[]
    def reserve(*args,**kwargs):
        calls.append(kwargs['probe']['case_id']);return {'id':'reservation_'+str(len(calls))}
    monkeypatch.setattr(r.accounting,'reserve',reserve)
    monkeypatch.setattr(r.accounting,'settle',lambda *args,**kwargs: settlements.append(args[1]) or {'halt_reason':None})
    monkeypatch.setattr(r,'credential',lambda model:'synthetic-local-only')
    class Response:
        status_code=200
        def json(self):
            return {'model':'deepseek-flash','usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
                'choices':[{'finish_reason':'length' if incomplete else 'stop','message':{'content':json.dumps({'rows':[{'row':len(calls)-1,'verdict':'acceptable','reason':'synthetic','evidence_refs':[]}]})}}]}
        @property
        def content(self):return json.dumps(self.json()).encode()
    monkeypatch.setattr(r,'post',lambda *args,**kwargs:Response())
    grant=tmp_path/'grant.json';put(grant,{'synthetic':True})
    result=r.execute(tmp_path,grant)
    assert len(calls)==(1 if incomplete else 2)==len(settlements)
    assert bool(result['stop']) is incomplete
    assert (tmp_path/'OPERATION_CLOSED.json').exists()
    with pytest.raises(FileExistsError):r.execute(tmp_path,grant)
    assert len(calls)==(1 if incomplete else 2)
