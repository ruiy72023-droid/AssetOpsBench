import importlib.util,json,sqlite3
from pathlib import Path
import httpx,pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('scoped_expert',ROOT/'scripts/industrial/scoped_expert_roundtrip_continuation_20261110.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def cfg(tmp_path):
 c={'paid_api_enabled':False,'batch_id':'test','batch_token_limit':2000000,'max_calls':30,'max_inflight':1,'max_input_bytes':64000,'max_output_tokens':8192,'allowed_models':['glm-5.3-flash'],'ledger_path':str(tmp_path/'ledger.sqlite'),'receipt_directory':str(tmp_path/'receipts')}
 with sqlite3.connect(c['ledger_path']) as db:
  db.execute('create table reservations (id text primary key,batch text,reserved integer,actual integer,status text)');db.execute('create table halted_batches (batch text primary key,reason text)');db.execute('create table task_envelopes (batch text primary key,scope text,status text)')
 return c


def test_exclusive_complete_envelope_preserves_capacity(tmp_path):
 c=cfg(tmp_path);m.admit(c,'scope-A')
 with pytest.raises(m.SpendingBlocked,match='another envelope'):m.admit(c,'scope-B')
 with sqlite3.connect(c['ledger_path']) as db:assert db.execute('select scope,status from task_envelopes').fetchone()==('scope-A','active')
 m.release(c,'scope-A')
 with sqlite3.connect(c['ledger_path']) as db:assert db.execute('select status from task_envelopes').fetchone()[0]=='released'


def test_insufficient_full_envelope_rejected_before_ownership(tmp_path):
 c=cfg(tmp_path);c['batch_token_limit']=m.ENVELOPE-1
 with pytest.raises(m.SpendingBlocked,match='envelope unavailable'):m.admit(c,'scope-A')
 with sqlite3.connect(c['ledger_path']) as db:assert db.execute('select count(*) from task_envelopes').fetchone()[0]==0


def test_provider_reservation_and_unknown_usage_stop(tmp_path,monkeypatch):
 c=cfg(tmp_path);m.admit(c,'scope-A');artifact=tmp_path/'art';artifact.mkdir();trace=tmp_path/'trace';p=m.ScopedProvider('monitoring',trace,c,'scope-A','test-plan',artifact)
 monkeypatch.setattr(m,'credential',lambda model:'fixture-key');real=httpx.Client;calls=[]
 def handle(req):
  calls.append(json.loads(req.content));return httpx.Response(200,request=req,json={'model':'glm-5.3-flash','choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,'tool_calls':[{'id':'call1','type':'function','function':{'name':'sim_read_state','arguments':'{}'}}]}}],'usage':None})
 monkeypatch.setattr(m.httpx,'Client',lambda **kw:real(transport=httpx.MockTransport(handle)))
 tools=[{'type':'function','function':{'name':'sim_read_state','parameters':{'type':'object','properties':{},'additionalProperties':False}}}]
 with pytest.raises(ValueError,match='usage'):p.chat([{'role':'user','content':'fixture'}],tools=tools,tool_choice='auto',_purpose='expert_monitoring',_task_scope='scope-A')
 assert len(calls)==1
 with sqlite3.connect(c['ledger_path']) as db:
  assert db.execute('select actual,status from reservations').fetchone()==(None,'http_200')
  assert db.execute('select count(*) from halted_batches').fetchone()[0]==1


def test_no_authorization_rejects_before_namespace_or_network(tmp_path,monkeypatch):
 monkeypatch.setattr(m,'OUT',tmp_path);(tmp_path/'plan.json').write_text('{}');(tmp_path/'authorization.json').write_text('{"approved":false}')
 with pytest.raises(m.SpendingBlocked,match='authorization'):m.main()
 assert not (tmp_path/'run_started.json').exists()


def test_role_output_limits_are_fixed():
 assert m.ROLE_OUTPUT['knowledge']==4096
 assert m.ROLE_OUTPUT['workorder']==2048
 assert m.MAX_CALLS==16
 assert m.ENVELOPE==8*(64000+4096)+8*(64000+2048)

def test_knowledge_invalid_json_is_not_repaired(tmp_path,monkeypatch):
 c=cfg(tmp_path);m.admit(c,'scope-A');artifact=tmp_path/'art';artifact.mkdir();p=m.ScopedProvider('knowledge',tmp_path/'trace',c,'scope-A','test-plan',artifact)
 monkeypatch.setattr(m,'credential',lambda model:'fixture-key');real=httpx.Client;sent=[]
 def handle(req):
  sent.append(json.loads(req.content));return httpx.Response(200,request=req,json={'model':'glm-5.3-flash','choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,'tool_calls':[{'id':'call1','type':'function','function':{'name':'submit_expert_result','arguments':'{\"asset_id\":'}}]}}],'usage':{'prompt_tokens':100,'completion_tokens':4096,'total_tokens':4196}})
 monkeypatch.setattr(m.httpx,'Client',lambda **kw:real(transport=httpx.MockTransport(handle)))
 tools=[{'type':'function','function':{'name':'submit_expert_result','parameters':{'type':'object','properties':{}}}}]
 with pytest.raises(json.JSONDecodeError):p.chat([{'role':'user','content':'fixture'}],tools=tools,tool_choice='auto',_purpose='expert_knowledge',_task_scope='scope-A')
 assert len(sent)==1 and sent[0]['max_tokens']==4096
 with sqlite3.connect(c['ledger_path']) as db:
  assert db.execute('select actual,status from reservations').fetchone()==(4196,'http_200')
  assert db.execute('select count(*) from halted_batches').fetchone()[0]==1
