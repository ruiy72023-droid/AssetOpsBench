"""Explicit model-selected action codec. It neither selects nor repairs a choice."""
import copy,json
from .schemas import Action
from .workorder_delegation import validate_delegation
from .coordinator_contract_20261117 import GUIDE,navigation

def candidates(view,schema):
    """Every native action family remains; IDs come only from the public view."""
    allowed=schema['properties']['action']['enum'];rows=[]
    def add(label,action,**params):
        if action not in allowed:return
        rows.append({'choice':f'C{len(rows):02d}','meaning':label,'action':{'task_id':view['task_id'],'state_version':view['state_version'],'action':action,**params}})
    add('读取实际报警、遥测，或核验真实恢复反馈','delegate_monitoring',instruction='读取当前设备实际状态和反馈；若已具备恢复窗口，调用verify_feedback核验并保存真实证书，否则说明实际缺口。')
    add('检索适用资料，或解决明确的资料缺口','delegate_knowledge',instruction='检索当前问题的适用依据，区分已证实事实、候选原因及需要现场检查的缺口；不声明未经核验的恢复。')
    add('提出下一项具体业务或控制方案；不执行、不代用户批准','delegate_workorder',workorder_intent='read_or_propose',instruction='依据当前目标、真实状态和适用证据，只提出下一项具体业务或控制方案，保存待批选项。')
    for option in view.get('approval_options',[]):
        if option['status']=='ready_for_approval':add('请求用户批准当前具体方案 '+option['proposal_id'],'request_approval',proposal_id=option['proposal_id'],instruction='请求用户批准此当前具体方案，保留其精确目标与权限边界。')
    for intent,identifier in [('execute_workorder',(view.get('proposal') or {}).get('id')),('execute_control_plan','control_plan')]:
        if not identifier:continue
        a=Action(task_id=view['task_id'],state_version=view['state_version'],action='delegate_workorder',workorder_intent=intent,proposal_id=identifier,instruction='执行当前已准确批准的方案，保存实际回执。')
        try:validate_delegation(view,a)
        except (ValueError,PermissionError):continue
        add('执行仍有效且已准确批准的当前方案 '+intent,'delegate_workorder',workorder_intent=intent,proposal_id=identifier,instruction=a.instruction)
    for op,status in view.get('operations',{}).items():
        add('核验实际操作 '+op+'（当前'+status+'）','verify_operation',operation_id=op,instruction='核验此同一操作的真实状态和回执，不重复执行。')
        add('请求按现行重试规则检查此操作是否允许重试 '+op,'retry_operation',operation_id=op,instruction='仅在现行规则与实际回执允许时重试同一操作，unknown不构成重试许可。')
    add('推进一个仿真时刻；不等于核验操作','wait_external',ticks=1,instruction='推进一个仿真时刻，随后仍须依据实际反馈和操作回执判断。')
    for role,result in view.get('expert_results',{}).items():
        fields=(result.get('full_result_ref') or {}).get('available_fields',['summary','proposal','execution'])
        for field in fields:add('读取已保存专家全文 '+role+'.'+field,'read_expert_result',expert_role=role,result_field=field,instruction='读取当前已保存的此专家结果字段，核对其实际依据。')
    add('重新检查当前本地依赖计划；不产生新的外部证据','replan_local',instruction='根据当前真实状态重新检查本地依赖；不把重规划当作获得批准或实际执行。')
    add('向用户询问完成任务必需的缺失信息；问题需自填','ask_user',question='',instruction='询问完成用户目标所必需的实际缺失信息。')
    add('将真实且持续的阻塞交接给合适角色；交接字段需自填','handoff',instruction='依据实际证据说明阻塞和恢复条件，申请人工接收交接，不伪造完成。')
    add('根据真实证据报告目标已完成；仍须通过原完工护栏','finish',lifecycle='COMPLETED',instruction='依据已保存的真实证据报告本任务目标结果；不把执行成功、草案或未经核验反馈称为设备恢复。')
    # Full native action escape retains tick counts, specific questions/handoffs,
    # uncommon variants and future action semantics. Never fill it automatically.
    rows.append({'choice':'CUSTOM','meaning':'使用完整原生Action；自行填写所有必要字段，仍按原Schema和护栏校验。','action':None})
    return rows

def messages(view,schema):
    menu=candidates(view,schema);public=[{k:r[k] for k in ['choice','meaning']} for r in menu]
    system=GUIDE+'\n本次使用显式动作编码：你自主选择choice。仅返回JSON {"choice":"某个候选编号"}。不得仅因候选顺序选择。ask_user另需question；handoff另需recipient_role,reason_code,question；CUSTOM另需完整native_action。其它编号不填写额外字段。编号只编码动作与当前已有真实ID，不是推荐路线。程序不排序评分、不替你选编号、不纠正非法编号。\n所有原生接口仍可经CUSTOM表达。\nSchema: '+json.dumps(schema,ensure_ascii=False)
    return [{'role':'system','content':system},{'role':'user','content':json.dumps({'navigation':navigation(view),'action_choices':public,'current_state':view},ensure_ascii=False,separators=(',',':'))}]

def decode(reply,view,schema):
    value=json.loads(reply);assert isinstance(value,dict) and isinstance(value.get('choice'),str)
    menu={r['choice']:r for r in candidates(view,schema)}
    if value['choice'] not in menu:raise ValueError('Unknown model choice; never repaired or selected by software')
    choice=value['choice']
    if choice=='CUSTOM':
        if set(value)!={'choice','native_action'}:raise ValueError('CUSTOM requires exact native_action')
        action=copy.deepcopy(value['native_action'])
    else:
        action=copy.deepcopy(menu[choice]['action']);extra={'ask_user':{'question'},'handoff':{'recipient_role','reason_code','question'}}.get(action['action'],set())
        if set(value)!={'choice'}|extra:raise ValueError('Unexpected or missing choice-specific fields')
        for k in extra:action[k]=value[k]
    parsed=Action.model_validate(action)
    if parsed.task_id!=view['task_id'] or parsed.state_version!=view['state_version']:raise ValueError('Wrong task identity')
    from jsonschema import Draft202012Validator
    Draft202012Validator(schema).validate(action)
    if parsed.action=='delegate_workorder':validate_delegation(view,parsed)
    return action
