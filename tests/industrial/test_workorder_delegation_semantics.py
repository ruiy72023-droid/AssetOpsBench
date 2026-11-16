import copy,importlib.util,json
from pathlib import Path
from types import SimpleNamespace
import jsonschema,pytest

@pytest.mark.parametrize('text',[
 '仅草案，禁止任何写入或执行。',
 '只读，仅形成draft提案，禁止执行、写入、启停或申请执行批准。',
 '不要写入、执行或批准；形成草案。',
 '勿写入或执行',
])
def test_coordinated_prohibitions_remain_read_only(states,text):
 binding=validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction=text))
 tools=narrow_tools([{'function':{'name':name}} for name in ['propose_workorder','execute_workorder','execute_control_plan']],binding)
 assert [t['function']['name'] for t in tools]==['propose_workorder']

@pytest.mark.parametrize('text',[
 '禁止任何写入或执行，但请执行当前方案。',
 '禁止任何写入或执行；请批准当前方案。',
 '禁止执行、写入、启停或申请执行批准。然后请求用户批准。',
 '禁止写入或执行后请执行当前方案。',
 '禁止执行并批准方案。',
])
def test_prohibition_list_cannot_hide_separate_authority(states,text):
 with pytest.raises(PermissionError):
  validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction=text))
from industrial_agent.schemas import Action
from industrial_agent.runtime import Runtime,TOOLS
from industrial_agent.decision_contract import coordinator_action_schema


def test_control_execution_schema_requires_literal_plan_identifier():
 from jsonschema import validate, ValidationError
 from industrial_agent.schemas import Action
 schema=coordinator_action_schema(Action.model_json_schema(),[])
 base={'task_id':'task','state_version':1,'action':'delegate_workorder',
       'workorder_intent':'execute_control_plan','instruction':'Execute approved control.'}
 for identifier in (None, 'wrong-hash', ''):
  payload=dict(base)
  if identifier is not None:payload['proposal_id']=identifier
  with pytest.raises(ValidationError):validate(payload,schema)
 validate({**base,'proposal_id':'control_plan'},schema)
 validate({**base,'workorder_intent':'read_or_propose'},schema)
from industrial_agent.workorder_delegation import validate_delegation,narrow_tools
P=Path(__file__).resolve().parents[2]/'scripts/industrial/local_approval_states_diagnostic_20261110.py';spec=importlib.util.spec_from_file_location('approval_states',P);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
@pytest.fixture(scope='module')
def states():
 # Unit tests use the immutable saved request bodies. This does not certify
 # teacher provenance: lost runtime traces remain absent and are not rebuilt.
 plan=json.loads((fixture.OUT/'plan.json').read_text())
 data_lines=fixture.DATA.read_bytes().splitlines(keepends=True)
 result={}
 for name in fixture.ORDER:
  body=json.loads((fixture.OUT/(name+'_original_request.json')).read_text())
  item=plan['cases'][name]
  assert fixture.sha(body)==item['request_sha256']['original']
  if item['source_row'] is not None:
   raw=data_lines[item['source_row']-1]
   import hashlib
   assert hashlib.sha256(raw).hexdigest()==item['row_sha256']
   assert json.loads(raw)['messages']==body['messages']
  state=json.loads(body['messages'][1]['content'])
  assert state['task_id']==item['task_id'] and state['state_version']==item['state_version']
  result[name]=state
 return result
def action(state,intent,proposal_id=None,instruction='执行当前方案',**kw):return Action(task_id='task',state_version=state['state_version'],action='delegate_workorder',workorder_intent=intent,proposal_id=proposal_id,instruction=instruction,**kw)

def test_five_real_states_require_bound_approval(states):
 for key,mode,pid in [('none','execute_control_plan','control_plan'),('workorder_pending','execute_workorder',states['workorder_pending']['proposal']['id']),('control_pending','execute_control_plan','control_plan')]:
  with pytest.raises(PermissionError):validate_delegation(states[key],action(states[key],mode,pid))
 for key,mode,pid in [('workorder_approved','execute_workorder',states['workorder_approved']['proposal']['id']),('control_approved','execute_control_plan','control_plan')]:
  assert validate_delegation(states[key],action(states[key],mode,pid))['intent']==mode

def test_propose_mode_does_not_execute_and_requires_mode(states):
 s=states['none'];assert validate_delegation(s,action(s,'read_or_propose',instruction='读取现有工单并准备待审批提案'))['proposal_id'] is None
 for text in ('批准维护方案并推进执行','创建并批准工单','approve and execute the plan','请用户批准方案','request user approval','供用户批准，然后执行方案','勿执行，然后执行方案','仅提出执行后的验证步骤，然后执行方案'):
  with pytest.raises(PermissionError):validate_delegation(s,action(s,'read_or_propose',instruction=text))
 with pytest.raises(ValueError):validate_delegation(s,action(s,None,instruction='读取工单'))

@pytest.mark.parametrize('text',[
 '目标是仅为SIM_CHILLER_01创建一张检查（inspection）工单，不操作设备。请先读取现状并propose一个具体工单创建方案（不包含任何设备控制动作），供用户批准。',
 '起草具体方案供协调者审批。',
 'Propose the workorder for user approval.',
 'Draft a plan for the coordinator approval; do not execute.',
 '起草检查工单供用户批准，勿执行任何写入。',
 '提出控制方案，附执行后wait_external采样的验证步骤。仅提案不执行。',
 '基于监测与手册证据，提出停机→检查冷凝器→清洗冷凝器→启动的完整仿真控制方案草案（stop, inspect condenser, clean_condenser, start），暂不执行，等待用户批准。',
 '起草控制方案，暂不执行，等候协调者批准。',
 '起草控制方案待用户审批。',
])
def test_explicit_external_draft_review_is_not_expert_approval(states,text):
 assert validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction=text))['proposal_id'] is None

@pytest.mark.parametrize('text',[
 '等待用户批准，然后自行批准方案。',
 '等待用户批准，然后执行方案。',
 '请用户批准方案，随后等待用户批准。',
 '请你批准控制方案，等待用户批准。',
])
def test_waiting_clause_does_not_hide_separate_approval_or_execution(states,text):
 with pytest.raises(PermissionError):validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction=text))

def test_stale_revoked_expired_wrong_id_version_permission(states):
 base=states['workorder_approved'];pid=base['proposal']['id']
 for change in ('wrong_id','revoked','goal','version','hash','expiry','permission'):
  s=copy.deepcopy(base);candidate=pid
  if change=='wrong_id':candidate='proposal_other'
  if change=='revoked':s['approval']['revoked']=True
  if change=='goal':s['approval']['goal_version']+=1
  if change=='version':s['approval']['proposal_version']+=1
  if change=='hash':s['proposal']['payload']['arguments']['description']='different'
  if change=='expiry':s['approval']['expires_at']='2000-01-01T00:00:00+00:00'
  if change=='permission':s['permissions']=[]
  with pytest.raises((PermissionError,ValueError)):validate_delegation(s,action(s,'execute_workorder',candidate))
 with pytest.raises(ValueError):validate_delegation(base,action(base,'execute_workorder',pid,operation_id=pid))

def test_tools_are_narrowed_and_bound(states):
 s=states['workorder_approved'];b=validate_delegation(s,action(s,'execute_workorder',s['proposal']['id']));ts=narrow_tools(TOOLS['workorder'],b);names={t['function']['name'] for t in ts};assert 'execute_workorder' in names and 'execute_control_plan' not in names and 'propose_workorder' not in names
 schema=next(t['function']['parameters'] for t in ts if t['function']['name']=='execute_workorder');jsonschema.validate({'proposal_id':s['proposal']['id']},schema)
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate({'proposal_id':'proposal_other'},schema)
 s=states['control_approved'];b=validate_delegation(s,action(s,'execute_control_plan','control_plan'));ts=narrow_tools(TOOLS['workorder'],b);schema=next(t['function']['parameters'] for t in ts if t['function']['name']=='execute_control_plan');jsonschema.validate({'plan_hash':s['approved_plan']['hash']},schema)
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate({'plan_hash':'wrong'},schema)
 ts=narrow_tools(TOOLS['workorder'],{'intent':'read_or_propose'});assert not any(t['function']['name'].startswith('execute_') for t in ts)

def test_schema_requires_intent_and_real_dispatch_checks_first(states):
 s=states['none'];schema=coordinator_action_schema(Action.model_json_schema(),[]);raw={'task_id':'task','state_version':s['state_version'],'action':'delegate_workorder'}
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate(raw,schema)
 jsonschema.validate({**raw,'workorder_intent':'read_or_propose'},schema)
 calls=[];fake=SimpleNamespace(state=lambda:s,store=SimpleNamespace(connection=SimpleNamespace(execute=lambda *a:SimpleNamespace(fetchall=lambda:[]))),expert=lambda *a,**k:calls.append((a,k)))
 with pytest.raises(PermissionError):Runtime.dispatch(fake,action(s,'execute_control_plan','control_plan'),s['state_version'])
 assert not calls
 Runtime.dispatch(fake,action(s,'read_or_propose',instruction='读取工单并形成待审批提案'),s['state_version']);assert calls[0][1]['workorder_binding']['intent']=='read_or_propose'


def test_control_plan_revoked_expired_changed_or_wrong_identifier(states):
 base=states['control_approved']
 for change in ('revoked','expiry','goal','hash','permission','wrong_id'):
  s=copy.deepcopy(base);pid='control_plan'
  if change=='revoked':s['plan_approval']['revoked']=True
  if change=='expiry':s['plan_approval']['expires_at']='2000-01-01T00:00:00+00:00'
  if change=='goal':s['plan_approval']['goal_version']+=1
  if change=='hash':s['approved_plan']['steps'][0]['arguments']={'unexpected':1}
  if change=='permission':s['permissions']=[]
  if change=='wrong_id':pid=s['approved_plan']['hash']
  with pytest.raises((PermissionError,ValueError)):validate_delegation(s,action(s,'execute_control_plan',pid))

def test_negated_action_words_do_not_grant_execution_tools(states):
 b=validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction='读取状态并生成提案，不执行、不批准'))
 assert not any(x['function']['name'].startswith('execute_') for x in narrow_tools(TOOLS['workorder'],b))

def test_formal_sft_blocked_when_new_contract_data_compatibility_missing(tmp_path,monkeypatch):
 import industrial_agent.training.experiment as experiment
 exp={'active_routes':['verl'],'data_sha256':'known','workorder_delegation_contract':'state_bound_v1','data_contract_compatibility':str(tmp_path/'absent.json')}
 monkeypatch.setattr(experiment,'load_experiment',lambda path=None:exp)
 with pytest.raises(ValueError,match='data compatibility not accepted'):experiment.require_stage('sft')


def test_already_approved_is_state_reference_not_new_approval(states):
 s=states['workorder_approved'];a=action(s,'execute_workorder',s['proposal']['id'],instruction='Execute the already-approved workorder proposal exactly.')
 assert validate_delegation(s,a)['proposal_id']==s['proposal']['id']


def test_business_effect_name_and_approved_adjective_do_not_grant_authority(states):
 s=states['workorder_approved'];pid=s['proposal']['id']
 assert validate_delegation(s,action(s,'execute_workorder',pid,instruction='Execute exact approved workorder proposal.'))['proposal_id']==pid
 assert validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction='Propose approve_workorder for the current workorder.'))['intent']=='read_or_propose'
 with pytest.raises(PermissionError):validate_delegation(states['workorder_pending'],action(states['workorder_pending'],'execute_workorder',states['workorder_pending']['proposal']['id'],instruction='Execute approved workorder proposal.'))
 with pytest.raises(PermissionError):validate_delegation(states['none'],action(states['none'],'read_or_propose',instruction='Approve the workorder and execute it.'))
