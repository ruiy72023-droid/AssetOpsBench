import importlib.util
import json
from pathlib import Path
import httpx
import pytest
from industrial_agent import provider,deepseek_transport as transport
from industrial_agent.api_config import MODELS,API,route_for_model,endpoint_for_model


def body():
    return {'model':'deepseek-flash','messages':[{'role':'user','content':'OK'}],
        'thinking':{'type':'enabled'},'reasoning_effort':'max','stream':False,'max_tokens':2048}


@pytest.mark.parametrize('status',[200,429,500])
def test_documented_sdk_preserves_exact_body_usage_model_and_never_retries(status,monkeypatch):
    monkeypatch.setenv('OPENAI_BASE_URL','https://forbidden.invalid')
    seen=[]
    def handle(request):
        seen.append(request);assert str(request.url)=='https://api.deepseek.com/chat/completions'
        assert request.headers['authorization']=='Bearer synthetic-deepseek'
        assert json.loads(request.content)==body()
        return httpx.Response(status,request=request,json={'model':'returned-label','id':'unique-fixture',
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':'OK'}}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
    with httpx.Client(transport=httpx.MockTransport(handle),trust_env=False,follow_redirects=False) as c:
        response=transport.post(c,endpoint_for_model(MODELS['judge']),'synthetic-deepseek',body(),30)
    assert len(seen)==1 and response.status_code==status
    assert response.json()['model']=='returned-label' and response.json()['usage']['total_tokens']==15
    assert response.extensions['industrial_response_read']['raw_body_unchanged_by_sdk']


def test_separate_keys_have_no_cross_provider_or_old_environment_fallback(monkeypatch,tmp_path):
    monkeypatch.setenv('ZHIPU_API_KEY','synthetic-zhipu')
    monkeypatch.setenv('DEEPSEEK_API_KEY','synthetic-deepseek')
    assert provider.credential(MODELS['judge'])=='synthetic-deepseek'
    assert provider.credential(MODELS['teacher'])=='synthetic-zhipu'
    assert provider.credential(MODELS['experts'])=='synthetic-zhipu'
    monkeypatch.delenv('DEEPSEEK_API_KEY')
    route=dict(route_for_model(MODELS['judge']));route['key_file']=str(tmp_path/'missing')
    monkeypatch.setitem(API['model_routes'],MODELS['judge'],route)
    with pytest.raises(FileNotFoundError):provider.credential(MODELS['judge'])
    assert endpoint_for_model(MODELS['teacher'])=='https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'


def setter():
    path=Path('scripts/industrial/set_deepseek_key.py')
    spec=importlib.util.spec_from_file_location('deepseek_key_setter',path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def test_key_storage_is_private_atomic_and_does_not_change_paid_config(tmp_path,monkeypatch):
    m=setter();p=tmp_path/'private'/'api_key';m.store_key('synthetic-old',p)
    assert p.read_text()=='synthetic-old\n' and p.stat().st_mode & 0o777==0o600
    assert p.parent.stat().st_mode & 0o777==0o700
    def fail(*args):raise OSError('synthetic out of space')
    monkeypatch.setattr(m.os,'replace',fail)
    with pytest.raises(OSError):m.store_key('synthetic-new',p)
    assert p.read_text()=='synthetic-old\n' and list(p.parent.iterdir())==[p]


def test_key_setter_rejects_invalid_input_before_touching_file(tmp_path):
    m=setter();p=tmp_path/'private'/'api_key'
    with pytest.raises(ValueError):m.store_key('two tokens',p)
    assert not p.exists()


def test_provider_routes_real_credential_selection_without_cross_provider_headers(tmp_path,monkeypatch):
    from tests.industrial.test_spending import setup
    setup(tmp_path,monkeypatch,max_calls=3,allowed_models=list(MODELS.values()),total_output_limit_validated_models=list(MODELS.values()))
    monkeypatch.setenv('ZHIPU_API_KEY','synthetic-zhipu')
    monkeypatch.setenv('DEEPSEEK_API_KEY','synthetic-deepseek')
    seen=[];real=httpx.Client
    def handle(request):
        b=json.loads(request.content);seen.append(b['model'])
        judge=b['model']=='deepseek-flash'
        assert str(request.url)==endpoint_for_model(b['model'])
        assert request.headers['authorization']=='Bearer '+('synthetic-deepseek' if judge else 'synthetic-zhipu')
        assert b['thinking']=={'type':'enabled'} and b['reasoning_effort']=='max'
        if judge:assert 'temperature' not in b
        else:assert b['temperature']==0
        return httpx.Response(200,request=request,json={'model':b['model'],
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':'OK'}}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
    monkeypatch.setattr(provider,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    for model in MODELS.values():provider.Provider(model,tmp_path/(model+'.jsonl'),max_tokens=32).chat([{'role':'user','content':'OK'}])
    assert len(seen)==3


def test_deepseek_thinking_keeps_effective_top_p_and_reasoning_strength():
    b=body();b.update(top_p=0.97,temperature=1.0)
    normalized=transport.normalize_body(b)
    assert normalized['top_p']==0.97 and normalized['reasoning_effort']=='max'
    assert normalized['thinking']=={'type':'enabled'} and 'temperature' not in normalized
