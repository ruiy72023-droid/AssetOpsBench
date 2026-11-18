"""Candidate-only action field contracts and source-preserving expert handoffs.

No route is chosen, no proposal/approval is inferred, no tool effect is repaired.
The original runtime and all frozen experiments remain unchanged.
"""
import copy,json
from .normal_prompt_20261117 import NormalRuntime,CHINESE_PROMPT
from .current_report_view_20261117 import partition,report_versions,GUIDANCE

VERSION='coordinator_readiness_v1_20261118'
COMMON={'task_id','state_version','action','instruction'}
FIELDS={
 'delegate_monitoring':set(),'delegate_knowledge':set(),
 'delegate_workorder':{'workorder_intent','proposal_id'},
 'verify_operation':{'operation_id'},'retry_operation':{'operation_id'},
 'replan_local':set(),'ask_user':{'question','missing_fields'},
 'request_approval':{'proposal_id','question'},
 'handoff':{'recipient_role','reason_code','question'},'finish':{'lifecycle'},
 'wait_external':{'ticks'},'read_expert_result':{'expert_role','result_field'},
}
REQUIRED={'delegate_workorder':['workorder_intent'],'verify_operation':['operation_id'],
 'retry_operation':['operation_id'],'ask_user':['missing_fields'],
 'request_approval':['proposal_id'],'handoff':['recipient_role'],
 'read_expert_result':['expert_role','result_field']}
RULES='''动作字段合同：每个动作只填写其字段表中的字段。delegate_workorder起草时workorder_intent=read_or_propose，必须省略proposal_id和operation_id；执行才绑定真实且当前已批准的proposal_id。所有delegate_workorder都省略operation_id。delegate_monitoring和delegate_knowledge只填共同字段；expert_role/result_field只用于read_expert_result。
知识已取得而现场原因待检查，不等于资料不可用。按实际缺口区分：资料缺口、现场待验证、后续恢复反馈、来源覆盖限制。不能用反复检索代替实际检查，也不能凭知识建议声称已有canonical方案。具体方案由工单专家提出，协调者请求准确批准；知识建议不能直接批准。是否需要哪项检查仍由你依据当前证据选择。
summary/gaps描述报告生成时的视野，完整历史结果按full_result_ref用read_expert_result读取，不必为了获取已保存字段重新委派。result_field不能附在委派上冒充全文读取。固定计划只含当前可确定的步骤；依赖未来检查的处置另案提出并准确批准。不要在尚未处置时把“恢复反馈未满足”当成检索前置条件。
错误区只说明上一个动作的真实拒绝及字段合同；你自行修正并选择下一步。不存在程序自动修复ID、批准或代执行。'''
EXPERT_RULES=''' Source-preserving handoff contract: keep the supported candidate checks separate from unknown inspection findings. Prefix each gap by one of [document_gap], [inspection_pending], [feedback_pending], [source_limit] according to its actual meaning; do not invent a status or mark any gap resolved without evidence. A pending inspection receipt cannot be obtained by further manual searches. Knowledge proposal is advisory only, never a canonical executable or approved plan. Use proposal.kind=knowledge_advisory; keep currently justified checks in candidate_checks and any receipt-dependent followup in deferred_followups, not conditional entries inside fixed_steps. Workorder alone calls propose_workorder/propose_control_plan. Keep each canonical plan fixed and unconditional; do not guess receipt findings. No role grants user/coordinator approval. Full cited originals must still be read at their advertised version in this delegation. Return actual evidence IDs, not operation IDs. Do not reread an unchanged original already supplied fully in this delegation; retain its actual source proof. A saved historical result does not by itself prove that you read the current original in this delegation.'''

def action_schema(base):
    result=copy.deepcopy(base)
    # Keep every action already available in the original state-bound schema.
    for name in result['properties']['action']['enum']:
        if name not in FIELDS:raise ValueError('action contract not defined: '+name)
        allowed=COMMON|FIELDS[name]
        then={'propertyNames':{'enum':sorted(allowed)},'properties':{},'required':REQUIRED.get(name,[])}
        for k in REQUIRED.get(name,[]):
            if k not in {'missing_fields'}:then['properties'][k]={'not':{'type':'null'}}
        if name=='ask_user':then['properties']['missing_fields']={'minItems':1}
        result.setdefault('allOf',[]).append({'if':{'properties':{'action':{'const':name}},'required':['action']},'then':then})
    result.setdefault('allOf',[]).extend([
        {'if':{'properties':{'action':{'const':'delegate_workorder'},'workorder_intent':{'const':'read_or_propose'}},'required':['action','workorder_intent']},'then':{'properties':{'proposal_id':{'type':'null'}}}},
        {'if':{'properties':{'action':{'const':'delegate_workorder'},'workorder_intent':{'enum':['execute_workorder','execute_control_plan']}},'required':['action','workorder_intent']},'then':{'required':['proposal_id'],'properties':{'proposal_id':{'type':'string','minLength':1}}}},
    ])
    return result

def validate_fields(value):
    name=value['action'];allowed=COMMON|FIELDS[name]
    extra=sorted(set(value)-allowed)
    if extra:raise ValueError(f'action field contract: {name} does not use {extra}; omit them, not null. No action has been executed.')
    if name=='delegate_workorder':
        intent=value.get('workorder_intent')
        if intent=='read_or_propose' and value.get('proposal_id') is not None:
            raise ValueError('action field contract: read_or_propose is drafting; omit proposal_id and operation_id. No proposal or approval is created by this error.')
    for key in REQUIRED.get(name,[]):
        if value.get(key) in (None,'',[]):raise ValueError(f'action field contract: {name} requires {key}; copy its actual value, never invent it.')

def messages(view,schema,versions=None):
    payload=partition(view,versions)
    payload['action_contract_version']=VERSION
    # Derived navigation is strictly the available-action field table, never a next action.
    table={a:sorted(COMMON|FIELDS[a]) for a in schema['properties']['action']['enum']}
    system=CHINESE_PROMPT+'\n'+RULES+'\n'+GUIDANCE+'\n字段表：'+json.dumps(table,ensure_ascii=False)
    system+='\n当前身份：'+json.dumps({k:view[k] for k in ['task_id','state_version']},ensure_ascii=False)
    # Full original field types and state-bound action choices are preserved.
    system+='\nSchema: '+json.dumps(action_schema(schema),ensure_ascii=False,separators=(',',':'))
    return [{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}]

class ReadinessRuntime(NormalRuntime):
    prompt_variant='chinese'
    def coordinator_messages(self,original,view,schema):
        return messages(view,schema,report_versions(self.store,view))
    def expert_context_guidance(self):
        return super().expert_context_guidance()+EXPERT_RULES
    def dispatch(self,action,version):
        validate_fields(action.model_dump(exclude_unset=True))
        return super().dispatch(action,version)
