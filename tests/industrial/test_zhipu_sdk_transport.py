import json
import httpx
import pytest
from industrial_agent import zhipu_sdk_transport as sdk


def body():
    return {'model':'glm-5.2','messages':[{'role':'user','content':'OK'}],
        'temperature':1.0,'stream':False,'max_tokens':2048,
        'thinking':{'type':'enabled'},'reasoning_effort':'max'}


@pytest.mark.parametrize('status',[200,429,500])
def test_official_create_preserves_raw_response_and_never_retries(status,monkeypatch):
    monkeypatch.setenv('ZAI_BASE_URL','https://forbidden.invalid')
    seen=[]
    def handle(request):
        seen.append(request)
        assert str(request.url)=='https://open.bigmodel.cn/api/paas/v4/chat/completions'
        assert request.headers['x-source-channel']=='python-sdk'
        b=json.loads(request.content)
        assert b['model']=='glm-5.2' and b['temperature']==0.99 and b['max_tokens']==2048
        assert b['thinking']=={'type':'enabled'} and b['reasoning_effort']=='max'
        return httpx.Response(status,request=request,json={'model':'glm-5.3',
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':'OK'}}],
            'usage':{'prompt_tokens':26,'completion_tokens':4,'total_tokens':30}})
    with httpx.Client(transport=httpx.MockTransport(handle),trust_env=False) as c:
        r=sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30)
    assert len(seen)==1 and r.status_code==status
    assert r.json()['model']=='glm-5.3'  # raw outer model must never be replaced by request
    assert r.json()['usage']['total_tokens']==30


def test_wire_mutation_is_blocked_before_network(monkeypatch):
    from zai.api_resource.chat.completions import Completions
    original=Completions.create
    def changed(self,**kw):
        kw['model']='glm-5.3'
        return original(self,**kw)
    monkeypatch.setattr(Completions,'create',changed)
    def forbidden(request):raise AssertionError('must not reach network')
    with httpx.Client(transport=httpx.MockTransport(forbidden)) as c:
        from zai.core._errors import APIConnectionError
        with pytest.raises(APIConnectionError) as caught:
            sdk.post(c,'https://open.bigmodel.cn/api/paas/v4/chat/completions','synthetic',body(),30)
        assert isinstance(caught.value.__cause__,ValueError)
        assert 'before send' in str(caught.value.__cause__)


def test_sdk_normalization_is_idempotent_and_refuses_other_model():
    b=body();b['temperature']=0
    normalized=sdk.normalize_body(b)
    assert b['temperature']==0 and normalized['temperature']==0.01 and normalized['do_sample'] is False
    assert sdk.normalize_body(normalized)==normalized
    b['model']='glm-5.3'
    with pytest.raises(ValueError):sdk.normalize_body(b)
