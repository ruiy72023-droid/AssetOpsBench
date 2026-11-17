"""Public state navigation and action-specific fields, without a chosen next action."""
import copy,json

GUIDE='''你是仿真维护协调者。根据当前目标和证据，自主选择一个下一步动作；不能让程序或专家代你决定或批准。输出一个简短JSON，仅填写所选动作对应的字段。原始状态和原Schema全部保留。
动作接口：
delegate_monitoring：读取设备实测，或依据真实多时刻反馈核验恢复。只填task_id,state_version,action,instruction。
delegate_knowledge：检索适用知识或解决一个明确的资料缺口。只填task_id,state_version,action,instruction。已经取得适用依据而尚缺现场检查，不等于继续检索能确认根因；可根据候选依据安排获批检查，检查回执才能确认原因。
delegate_workorder：只提案用workorder_intent=read_or_propose，省略proposal_id与operation_id；请求专家提出下一项具体业务或控制方案，不让专家请求或授予用户批准。执行当前已准确获批方案用execute_workorder＋真实工单proposal_id，或execute_control_plan＋literal control_plan。不得把起草和执行混用。
request_approval：协调者请求批准，proposal_id取当前approval_options的ready_for_approval项。它只批准已存在的具体方案，不创建方案、不执行。already_approved不是需要重新起草的状态；批准仍须与当前方案及目标绑定。stale必须先修复实际依赖。
read_expert_result：只在需要已保存全文时填expert_role和result_field。其它委派不需要这两个字段。
verify_operation/retry_operation：用真实operation_id；证据ID不是操作ID。unknown不是可重试许可。wait_external只推进仿真时间，不核验结果。
finish：须实际达到本任务目标。查询只回答观测，草案只交付草案；维修闭环须真实处置、有效恢复反馈及任务要求的工单完成，不能凭工具返回成功宣称恢复。handoff/ask_user只在实际存在必要缺口时使用，不为避免失败而提前交接。
知识缺口要分清：OEM文档适用性、项目合成规则、现场故障原因、未发生的恢复反馈是不同问题。项目合成报警无OEM同名映射，不等于已确认适用的参考资料不可用。无失效目录条目不自动否定实际检索到的适用手册。没有现场检查回执时，原因仍是候选；先获得明确授权和检查，再据回执选处置，不能猜隐藏答案。
避免重复无变化的读数、检索和草案；只有存在新的具体问题、来源变化、过时证据或实际服务缺口时才重复。批准、执行、恢复三个判断分别依据真实字段。用户公开目标决定设定值，不猜私有值。工单实际流转为WAPPR→APPR→INPRG→COMP，每次写入须具体批准；工具权限、停机前置、幂等和护栏始终有效。
注意：navigation只是当前公开字段索引，不是正确动作或维修配方。全部原始状态在current_state，原Schema是最终接口约束。task_id和state_version必须原样复制；instruction用一句话，禁止填无关默认字段或粘贴长hash。
'''

def navigation(view):
    results={}
    for role,r in view.get('expert_results',{}).items():
        results[role]={k:copy.deepcopy(r[k]) for k in ['summary','gaps','evidence_ids','full_result_ref'] if k in r}
    docs=[]
    for eid,e in view.get('evidence',{}).items():
        content=e.get('content')
        if e.get('source_tool')=='search_fault_docs' and isinstance(content,dict):
            docs.append({'evidence_id':eid,'source_id':e.get('source_id'),'source_version':e.get('source_version'),'source_authority':content.get('source_authority'),'applicability_status':content.get('applicability_status'),'title':content.get('title')})
    return {'scope':'Only copied public state fields. No next action, hidden label or inferred readiness.',
            'identity':{k:view[k] for k in ['task_id','state_version']},
            'goal':view.get('goal'),'authorized_goal_kind':view.get('authorized_goal_kind'),
            'saved_expert_results':results,'retrieved_document_applicability':docs,
            'approval_options':copy.deepcopy(view.get('approval_options',[])),
            'proposal':copy.deepcopy(view.get('proposal')),'approved_plan':copy.deepcopy(view.get('approved_plan')),
            'plan_progress':copy.deepcopy(view.get('plan_progress')),'operations':copy.deepcopy(view.get('operations',{})),
            'recorded_completion_certificate_ids':sorted(view.get('completion_certificates',{})),
            'last_dispatch_error':copy.deepcopy(view.get('last_dispatch_error'))}

def field_contract(schema):
    """Describe all published actions; does not rank, mask or select them."""
    fields={
        'delegate_monitoring':[], 'delegate_knowledge':[],
        'delegate_workorder':['workorder_intent','proposal_id only for execution'],
        'request_approval':['proposal_id'], 'verify_operation':['operation_id'],
        'retry_operation':['operation_id'], 'wait_external':['ticks'],
        'read_expert_result':['expert_role','result_field'],
        'ask_user':['question','missing_fields'], 'handoff':['recipient_role','reason_code','question'],
        'finish':['lifecycle'], 'replan_local':[],
    }
    return {a:{'common_fields':['task_id','state_version','action','instruction'],'action_fields':fields.get(a,['See original schema; do not infer defaults'])} for a in schema['properties']['action']['enum']}

def messages(view,schema,variant='contract_navigation'):
    assert variant in {'contract_only','contract_navigation'}
    body={'navigation':navigation(view),'current_state':view} if variant=='contract_navigation' else {'current_state':view}
    return [{'role':'system','content':GUIDE+'\n动作字段表：'+json.dumps(field_contract(schema),ensure_ascii=False)+'\n当前身份：'+json.dumps({k:view[k] for k in ['task_id','state_version']},ensure_ascii=False)+'\nSchema: '+json.dumps(schema,ensure_ascii=False)},
            {'role':'user','content':json.dumps(body,ensure_ascii=False,separators=(',',':'))}]
