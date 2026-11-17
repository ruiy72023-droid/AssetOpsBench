import importlib.util,json,sqlite3,sys
from pathlib import Path
import httpx,pytest
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'))
spec=importlib.util.spec_from_file_location('budget_transport_under_test',ROOT/'scripts/industrial/run_glm_accounting_only_20261114.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def plan(tmp_path,effort='max'):
    return {'role_max_tokens':{'coordinator':4096,'expert':16384},'operator_stop_path':str(tmp_path/'stop'),'task_scope':'fixture','max_input_bytes':96000,'max_calls':120,'reservation_limit':1280000,'coordinator_generation':{'thinking':{'type':'enabled'},'reasoning_effort':'low'},'expert_generation':{'thinking':{'type':'enabled'},'reasoning_effort':effort},'expert_http_timeout_seconds':900}

@pytest.mark.parametrize('role',['knowledge','monitoring','workorder','coordinator'])
@pytest.mark.parametrize('effort',['max','low'])
def test_frozen_expert_generation_reaches_actual_transport_without_changing_coordinator(tmp_path,monkeypatch,role,effort):
    requests=[];settled=[];timeouts=[]
    def respond(request):
        b=json.loads(request.content);requests.append(b)
        return httpx.Response(200,json={'model':b['model'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'{}'}}],'usage':{'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}})
    client=httpx.Client
    def factory(**kw):
        timeouts.append(kw['timeout']);return client(transport=httpx.MockTransport(respond),trust_env=False)
    monkeypatch.setattr(m.httpx,'Client',factory)
    monkeypatch.setattr(m,'credential',lambda model:'SYNTHETIC_TEST_KEY')
    monkeypatch.setattr(m,'_reserve_controlled',lambda *a,**kw:{'id':'one'})
    monkeypatch.setattr(m,'settle',lambda *a,**kw:settled.append(a) or {})
    p=m.ScopedProvider(role,tmp_path/'trace',{},plan(tmp_path,effort),tmp_path)
    p.chat([{'role':'user','content':'Synthetic public fixture'}],_purpose='teacher_coordinator' if role=='coordinator' else 'expert_'+role,_task_scope='fixture')
    assert len(requests)==len(settled)==1
    assert timeouts==[300 if role=='coordinator' else 900]
    assert requests[0]['max_tokens']==(4096 if role=='coordinator' else 16384)
    assert requests[0]['reasoning_effort']==('low' if role=='coordinator' else effort)

@pytest.mark.parametrize('override',[{'thinking':{'type':'disabled'},'reasoning_effort':'low'},{'thinking':{'type':'enabled'},'reasoning_effort':'high'},{'thinking':{'type':'enabled'},'reasoning_effort':'max','arbitrary':'option'}])
def test_unvalidated_expert_setting_stops_before_reservation(tmp_path,monkeypatch,override):
    p=plan(tmp_path);p['expert_generation']=override
    monkeypatch.setattr(m,'credential',lambda model:pytest.fail('Must reject before credentials or request'))
    with pytest.raises(m.SpendingBlocked,match='unvalidated expert generation'):
        m.ScopedProvider('knowledge',tmp_path/'trace',{},p,tmp_path).chat([], _purpose='expert_knowledge',_task_scope='fixture')

def test_request_cannot_override_frozen_expert_effort(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'credential',lambda model:pytest.fail('No request allowed'))
    with pytest.raises(m.SpendingBlocked,match='per-request expert generation'):
        m.ScopedProvider('knowledge',tmp_path/'trace',{},plan(tmp_path),tmp_path).chat([],reasoning_effort='low',_purpose='expert_knowledge',_task_scope='fixture')

def test_campaign_cap_includes_all_expert_roles_and_stops_before_credentials(tmp_path,monkeypatch):
    ledger=tmp_path/'ledger.sqlite'
    with sqlite3.connect(ledger) as db:
        db.execute('CREATE TABLE operation_accounting (operation_id TEXT)');db.execute("INSERT INTO operation_accounting VALUES ('fixed')")
    fee=tmp_path/'fee.json';fee.write_text(json.dumps({'operation_id':'fixed'}));cfg={'ledger_path':str(ledger),'operation_fee_waiver':{'path':str(fee)}};p=plan(tmp_path);p['campaign_request_limit']=1
    monkeypatch.setattr(m,'credential',lambda model:pytest.fail('No extra call permitted'))
    with pytest.raises(m.SpendingBlocked,match='campaign request limit'):
        m.ScopedProvider('workorder',tmp_path/'trace',cfg,p,tmp_path).chat([],_purpose='expert_workorder',_task_scope='fixture')
