import copy,importlib.util,json
from pathlib import Path
import httpx,pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('diversity_v6',ROOT/'scripts/industrial/run_glm_boundary_budget_pilot_v6_20261114.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
SOURCE=ROOT/'artifacts/industrial/data_diversity_revision_20261113/teacher_pilot_v4_20261114/case_01/18c8ac4aa2f449b4b106eaf4952935b0_response.json'


@pytest.mark.parametrize('enabled',[True,False])
def test_scoped_provider_settles_known_usage_and_defers_only_when_frozen(tmp_path,monkeypatch,enabled):
    data=json.loads(SOURCE.read_text())['data'];settled=[];seen=[]
    def respond(req):seen.append(req);return httpx.Response(200,json=copy.deepcopy(data))
    cls=httpx.Client;monkeypatch.setattr(m.httpx,'Client',lambda **kw:cls(transport=httpx.MockTransport(respond),trust_env=False))
    monkeypatch.setattr(m,'credential',lambda model:'TEST_KEY')
    monkeypatch.setattr(m,'_reserve_controlled',lambda *a,**kw:{'id':'test-reservation'})
    monkeypatch.setattr(m,'settle',lambda *a,**kw:settled.append((a,kw)) or {})
    plan={'role_max_tokens':{'coordinator':4096,'expert':8192},'operator_stop_path':str(tmp_path/'stop.json'),'task_scope':'task-scope','max_input_bytes':96000,'max_calls':80,'reservation_limit':640000}
    if enabled:plan['tool_argument_validation']='runtime_bounded_feedback_v1'
    provider=m.ScopedProvider('workorder',tmp_path/'trace.jsonl',{},plan,tmp_path)
    if enabled:
        msg,usage=provider.chat([{'role':'user','content':'Synthetic fixture'}],_purpose='expert_workorder',_task_scope='task-scope')
        assert msg==data['choices'][0]['message'] and usage['total_tokens']==11215
    else:
        with pytest.raises(m.SpendingBlocked):provider.chat([{'role':'user','content':'Synthetic fixture'}],_purpose='expert_workorder',_task_scope='task-scope')
    assert len(seen)==len(settled)==1
    args,kwargs=settled[0];assert args[1]['total_tokens']==11215 and args[2]==200
    assert kwargs['failure_reason']==(None if enabled else 'JSONDecodeError')
