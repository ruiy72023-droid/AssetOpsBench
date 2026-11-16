"""No network: outer model vs nested decoys, SDK mutation, and response isolation."""
import copy
import hashlib
import json
import httpx
import pytest
from zai import ZhipuAiClient
from zai.api_resource.chat.completions import Completions
from industrial_agent import zhipu_sdk_transport as sdk
from tests.industrial.test_zhipu_sdk_transport import body


def payload(model,number=0):
    return {'id':f'response_{number}','request_id':f'request_{number}','model':model,
        'choices':[{'index':0,'model':'nested-decoy','finish_reason':'stop','message':{
            'role':'assistant','model':'message-decoy','content':'I am glm-5.3. {"model":"content-decoy"}'}}],
        'usage':{'prompt_tokens':26,'completion_tokens':4,'total_tokens':30}}


@pytest.mark.parametrize('outer',['glm-5.2','glm-5.3',None])
def test_raw_sdk_typed_and_json_paths_read_outer_field_only(outer):
    data=payload(outer)
    if outer is None:del data['model']
    original=json.dumps(data,ensure_ascii=False).encode()
    def handle(request):return httpx.Response(200,request=request,content=original,headers={'content-type':'application/json'})
    with httpx.Client(transport=httpx.MockTransport(handle)) as c:
        r=sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30)
    audit=r.extensions['industrial_response_read']
    assert json.loads(r.content).get('model')==r.json().get('model')==outer
    assert audit['raw_outer_model_before_sdk_parse']==audit['sdk_object_model']==outer
    assert audit['raw_body_unchanged_by_sdk'] and r.content==original
    assert audit['raw_body_sha256_before_sdk_parse']==hashlib.sha256(original).hexdigest()


def test_sdk_object_mutation_cannot_overwrite_project_raw_response(monkeypatch):
    original=Completions.create
    def altered(self,**kwargs):
        result=original(self,**kwargs);result.model='sdk-object-decoy';return result
    monkeypatch.setattr(Completions,'create',altered)
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,request=req,json=payload('glm-5.2')))) as c:
        r=sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30)
    assert r.extensions['industrial_response_read']['sdk_object_model']=='sdk-object-decoy'
    assert r.json()['model']=='glm-5.2'
    assert r.extensions['industrial_response_read']['raw_body_unchanged_by_sdk']


def test_reused_http_client_never_reuses_previous_response_or_hooks():
    sequence=['glm-5.3','glm-5.2','glm-5.3'];seen=[]
    def handle(req):
        n=len(seen);seen.append(n)
        return httpx.Response(200,request=req,json=payload(sequence[n],n))
    with httpx.Client(transport=httpx.MockTransport(handle)) as c:
        result=[sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30) for _ in sequence]
        assert c.event_hooks=={'request':[],'response':[]}
    assert [r.json()['model'] for r in result]==sequence
    assert [r.json()['id'] for r in result]==['response_0','response_1','response_2']


def test_historical_saved_sdk_response_replays_without_model_rewrite():
    from pathlib import Path
    p=Path('artifacts/industrial/glm52_sdk_probe_20261108/identity/6be55611e4e7466da0c7bf794aceecdf_response.json')
    data=json.loads(p.read_text())['data'];before=copy.deepcopy(data)
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,request=req,json=data))) as c:
        r=sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30)
    assert r.json()==before and data==before
    assert r.extensions['industrial_response_read']['sdk_object_model']=='glm-5.3'
    assert r.extensions['industrial_response_read']['raw_outer_model_before_sdk_parse']=='glm-5.3'
