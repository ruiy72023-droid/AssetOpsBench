"""HTTP failures are auditable, redacted, settled once and never retried."""
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('diversity_provider_v5',ROOT/'scripts/industrial/run_glm_boundary_budget_pilot_v5_20261114.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


@pytest.mark.parametrize('json_error',[True,False])
def test_429_diagnostic_redacts_secret_and_retains_unknown_usage(tmp_path,monkeypatch,json_error):
    requests=[];settlements=[];reservations=[]
    plan={'role_max_tokens':{'coordinator':4096,'expert':8192},'operator_stop_path':str(tmp_path/'stop.json'),
          'task_scope':'task-scope','max_input_bytes':96000,'max_calls':40,'reservation_limit':320000,
          'coordinator_generation':{'thinking':{'type':'enabled'},'reasoning_effort':'low'}}
    def reserve(*args,**kwargs):
        reservations.append(kwargs);return {'id':'test-reservation'}
    def respond(request):
        requests.append(json.loads(request.content))
        if json_error:return httpx.Response(429,json={'error':{'code':'limited','message':'Quota denied TEST_ONLY_SECRET','internal_secret':'never log this'}},headers={'retry-after':'60','x-request-id':'provider-id'})
        return httpx.Response(429,text='not JSON TEST_ONLY_SECRET')
    cls=httpx.Client
    monkeypatch.setattr(m.httpx,'Client',lambda **kw:cls(transport=httpx.MockTransport(respond),trust_env=False))
    monkeypatch.setattr(m,'credential',lambda model:'TEST_ONLY_SECRET')
    monkeypatch.setattr(m,'_reserve_controlled',reserve)
    monkeypatch.setattr(m,'settle',lambda *a,**kw:settlements.append((a,kw)) or {})
    provider=m.ScopedProvider('coordinator',tmp_path/'trace.jsonl',{},plan,tmp_path)
    with pytest.raises(m.SpendingBlocked,match='stops on model error'):
        provider.chat([{'role':'user','content':'Synthetic fixture'}],_purpose='teacher_coordinator',_task_scope='task-scope')
    assert len(requests)==len(reservations)==len(settlements)==1
    assert requests[0]['max_tokens']==4096 and requests[0]['reasoning_effort']=='low'
    args,kwargs=settlements[0];assert args[1] is None and args[2]==429
    raw=(tmp_path/'trace.jsonl').read_text()
    assert 'TEST_ONLY_SECRET' not in raw and 'never log this' not in raw
    event=next(x for x in map(json.loads,raw.splitlines()) if x['kind']=='provider_http_error')
    assert event['http_status']==429 and event['reservation_id']=='test-reservation' and not event['automatic_retry']
    assert provider.last_usage is None
    if json_error:assert event['diagnostic']['message']=='Quota denied [REDACTED_KEY]'
    else:assert event['diagnostic']=={'body_format':'non_json_error'}
