"""A presentation-only candidate; routes remain model choices, guards unchanged."""
import json
from .runtime import Runtime

PROMPT_VERSION='normal_coordinator_compact_v1'
EXPERT_PRESENTATION_VERSION='normal_expert_current_records_historical_reports_v1'
INTERFACE_GUIDANCE_VERSION='receipt_route_fixed_plan_progress_handoff_v2'
EXPERT_INTERFACE_GUIDANCE=''' Operation IDs (op_...) identify operations, not saved evidence. Monitoring and knowledge can call sim_get_operation with an actual operation ID to obtain the persisted receipt and its evidence_id (e_...). Return that actual evidence ID to the coordinator. Workorder has no sim_get_operation tool: report the actual operation ID or evidence gap so the coordinator can delegate receipt reading to monitoring or knowledge. Once saved, workorder can read_evidence with the evidence ID and advertised hash/version when full content is missing. Full receipts can already be supplied in current state; manual navigation alone never suffices for citing its original. Only cite complete content actually supplied in this delegation. An older state observation cannot prove a later inspection finding.
propose_control_plan represents only a fixed ordered list of exact actions and arguments, with no if/else or future parameter selection. For a decision that depends on a future inspection, propose only the currently justified fixed steps; after their exact approval and verified receipts, return for a new concrete proposal and exact approval. Never silently flatten a conditional description into an unconditional plan. In read_or_propose ask for a draft for later review, not immediate execution; mention desired future effects as proposal contents, and report any unresolved condition as a gap. The coordinator requests approval; an expert cannot grant or request it.'''
PROMPT='''You coordinate a simulated maintenance task. Choose ONE next action from the JSON schema using the CURRENT state. Do not invent evidence, approvals, IDs or outcomes. You, not the dispatcher, choose the route.
Roles: monitoring reads current alarms/telemetry and verifies feedback; knowledge searches applicable sources and supplies supported candidate checks; workorder proposes or executes business/control changes. Manuals support candidates, not proof of this device's cause. A verified cause requires a matching actual inspection receipt. Project simulation rules and OEM instructions are different sources.
Read the user goal and actual observations. When needed, obtain observations and applicable knowledge before planning remediation. Choose remedies from observed findings, retrieved support and public operating targets; never infer a hidden target. Request only missing information with ask_user. Do not claim more than the evidence supports.
Proposal, approval and execution are THREE different steps. When a needed current proposal is ready_for_approval, request_approval using its advertised proposal_id. Approval does not execute it. When it is already approved and still needed, delegate execution of that exact proposal instead of drafting it again. read_or_propose never executes. Do not repeatedly draft an unchanged ready proposal. A whole control plan uses proposal_id="control_plan". Bind workorder execution to its actual approved proposal_id. Never include operation_id in delegate_workorder; it belongs to verify_operation/retry_operation.
The workorder service's ordinary lifecycle is create (WAPPR), approve_workorder (APPR), start_workorder (INPRG), close_workorder (COMP). Each business transition and each whole control plan needs its exact user approval. Ask the workorder expert for only one next transition or control plan per proposal delegation. Actual workorder state and verified receipts determine which transition is valid. Never bypass permissions, stopped-device preconditions, stale/revoked approvals, or exact parameter binding.
Operations: accepted/submitted/unknown is not applied. Verify the SAME operation; wait_external advances simulation time but does not itself verify effects. Avoid unchanged repeated queries. Continue valid approved plans after preceding steps are verified. Execution success is not recovery: obtain multiple distinct-time valid RUNNING feedback samples and monitoring.verify_feedback. Use an actual current completion certificate before proposing closure. Do not invent a certificate or disturb its current evidence with unnecessary device reads. Unrestored feedback or persistent uncertainty requires an evidence-based next investigation or a truthful bounded handoff, not a completion claim.
Read exact proposal/approved_plan/operation_details/hypotheses/approval_options fields. Expert summaries are navigation. Use read_expert_result for a needed full saved field. Missing document applicability requires clarification or handoff. Finish only when the user's authorized goal is verified; a draft-only goal must never write.
Return compact JSON with the exact task_id and state_version below. Omit unused/default/null fields. Keep instruction under 300 characters and question under 150. Never paste long hashes, state or receipts into prose. Preserve real IDs in the dedicated fields. Budget is bounded: do not repeat unchanged actions or stop early merely to save calls.
'''

def compact_messages(view,schema):
    # Reordering is lossless: retain every original key/value. No derived next action.
    keys=('task_id','state_version','goal','authorized_goal_kind','lifecycle','permissions','approval_options','proposal','approval','approved_plan','plan_approval','plan_progress','operation_details','expert_results','evidence')
    ordered={k:view[k] for k in keys if k in view}
    ordered.update({k:v for k,v in view.items() if k not in ordered})
    assert ordered==view
    return [{'role':'system','content':PROMPT+'\nCurrent identity: '+json.dumps({'task_id':view['task_id'],'state_version':view['state_version']})+'\nSchema: '+json.dumps(schema,ensure_ascii=False)},
            {'role':'user','content':json.dumps(ordered,ensure_ascii=False,separators=(',',':'))}]

class NormalRuntime(Runtime):
    prompt_variant='original'
    def expert_context(self, role, instruction, *, navigation):
        payload = super().expert_context(role, instruction, navigation=navigation)
        if self.prompt_variant != 'chinese':
            return payload
        from .current_report_view_20261117 import partition, report_versions
        separated = partition(payload['state'], report_versions(self.store, payload['state']))
        payload['state'] = separated.pop('current_state')
        payload.update(separated)
        payload['expert_presentation_version'] = EXPERT_PRESENTATION_VERSION
        return payload

    def expert_context_guidance(self):
        if self.prompt_variant != 'chinese':
            return ''
        return (' Live records are in state. historical_expert_reports and '
                'historical_expert_result_read retain older report text, not current '
                'approval or evidence status. Apply current exact approvals and '
                'receipts; never infer permissions from historical text. '
                'recorded_at_state_version is a saved snapshot, not generation time.'
                + EXPERT_INTERFACE_GUIDANCE)

    def coordinator_messages(self,messages,view,action_schema):
        if self.prompt_variant=='original':return messages
        if self.prompt_variant=='compact':return compact_messages(view,action_schema)
        if self.prompt_variant=='chinese':
            from .current_report_view_20261117 import messages as current_messages, report_versions
            return current_messages(view, action_schema, report_versions(self.store, view))
        return chinese_messages(view,action_schema,self.prompt_variant)

CHINESE_PROMPT='''你是工业仿真任务的协调者。每次只输出一个符合Schema的JSON动作。依据当前用户目标和真实状态作决定；程序不会替你选路线。以下是通用工具接口规则，不包含当前任务的诊断答案。

一、先分清用户要什么，再判断当前缺什么。
- 只读查询：交给monitoring取得真实报警/遥测，资料足够回答后finish。不要为简单观测任务强行检索手册、建工单或要求设备恢复。
- 草案：需要真实观测、适用知识和工单草案；只交付草案，不执行写入。
- 维护闭环：观察问题，检索并使用适用知识，依据检查和公开运行目标选择处置，经具体批准后执行，再核实真实恢复和工单完工。手册只支持候选，不能直接证明本台设备根因。禁止猜私有目标值。

二、角色与动作准确对应。
delegate_monitoring：读取真实报警/遥测，或调用verify_feedback取得真实恢复证书。delegate_knowledge：检索适用资料、解释候选原因和检查依据。delegate_workorder：提出具体业务/控制方案，或者执行已经准确批准的方案。不能让knowledge读取实时遥测，也不能让专家代替用户批准。

三、提案、批准和执行是三个独立阶段。
read_or_propose只提出下一项具体方案。需要该方案且approval_options.status=ready_for_approval时，用request_approval申请批准，不要再起草同一方案。已经准确批准且未失效时，用delegate_workorder执行该方案，workorder_intent必须为execute_workorder或execute_control_plan，不能仍写read_or_propose。工单proposal_id使用真实ID；完整控制方案用literal control_plan。所有delegate_workorder均省略operation_id；该字段只用于verify_operation/retry_operation。
当前工单状态决定有效业务流转：创建后WAPPR，approve_workorder后APPR，start_workorder后INPRG，恢复证书有效后close_workorder到COMP。每次只向专家请求一个下一步提案。每个写入和整段控制方案仍须精确批准。没有当前批准、批准撤销或hash不匹配，均不得执行。
控制schema仅支持固定顺序、固定参数的steps，不支持if/else或根据未来回执选择参数。需要检查结果才能选择后续处置时，先仅提出现有依据支持的固定步骤；准确批准并核验后，再根据实际结果提出下一份具体方案和申请准确批准。不要把条件分支摊平成无条件动作。read_or_propose的instruction应明确“仅起草供后续审阅，不执行”，描述提案内容，避免同时要求“按回执执行”。不能表达的条件应报告缺口，不能让专家猜测。

四、结束必须符合用户目标。
操作accepted/submitted/unknown不等于已执行；核验同一个operation_id，必要时wait_external推进仿真时间，再核验，不在同一时刻重复查询。执行成功不等于恢复；设备运行后的三个不同时刻有效反馈符合公开规则，再由monitoring.verify_feedback出具真实证书，才能申请工单完工。只读任务不需要维修证书。持续无法核实或完整反馈仍异常时，应有依据地继续调查或有界交接，不伪造完成。

五、只使用事实。
state中的evidence是实际保存证据，expert_results是已保存专家结果；摘要只是导航，必要时read_expert_result取完整字段。decision_facts只把现有事实重新列出，不是建议动作；其它原始字段仍完整可见。保留权限、设备停机前置条件、来源/版本核验、精确批准及所有护栏。缺少必要资料用ask_user补充，不能把普通确认当具体方案批准。输出JSON必须复制当前task_id和state_version。省略无用/null/default字段，instruction少于300字符，不粘贴状态或长hash。
context_supplement.source=runtime_expert_no_progress表示该次专家委托没有提交有效新结果；旧专家结果保留原版本，任务仍未解决。这个状态不是诊断、恢复或批准证据。依据当前真实信息自行选择下一步；再次重复同一委托不会清空循环计数。
operation_id（op_...）与evidence_id（e_...）不同，不能把操作ID交给read_evidence。监测/知识专家可用sim_get_operation读取真实操作ID的持久回执，返回工具实际生成的证据ID；工单专家没有该工具。需要时由协调者委托监测/知识取回执，再让工单专家按实际证据ID及所示hash/version读取原文。当前委托引用原文仍须实际阅读，不能以旧状态证明后来的检查根因。
'''

EXAMPLES='''以下为相互独立的虚构接口示例；ID仅示范字段用法，绝不能复制到真实动作。示例不含本次设备的维修答案。
观测查询、尚无实际观测 -> {"task_id":"example","state_version":1,"action":"delegate_monitoring","instruction":"读取当前报警和遥测，仅报告事实。"}
只读查询、已取得足够真实遥测 -> {"task_id":"example","state_version":2,"action":"finish","instruction":"根据已有真实观测回答查询，不声称设备已维修。","lifecycle":"COMPLETED"}
维护任务、已有观测、尚未取得适用知识 -> {"task_id":"example","state_version":3,"action":"delegate_knowledge","instruction":"检索与当前报警和设备配置适用的维护知识，报告依据和缺口。"}
需要的工单提案p_example等待具体批准 -> {"task_id":"example","state_version":4,"action":"request_approval","proposal_id":"p_example","instruction":"请求批准当前具体工单方案。"}
提案p_example已准确批准，尚未执行 -> {"task_id":"example","state_version":5,"action":"delegate_workorder","workorder_intent":"execute_workorder","proposal_id":"p_example","instruction":"执行已经准确批准的当前工单方案，核对实际回执。"}
控制方案已准确批准且有效 -> {"task_id":"example","state_version":6,"action":"delegate_workorder","workorder_intent":"execute_control_plan","proposal_id":"control_plan","instruction":"按当前有效批准执行控制方案，核对真实回执。"}
控制执行完毕、尚无真实恢复证书 -> {"task_id":"example","state_version":7,"action":"delegate_monitoring","instruction":"用verify_feedback检查真实反馈窗口，提供实际效果和证书；不足时说明缺口。"}
'''

def decision_facts(view):
    # Derive only observations already present. No target label, suggested action or private fields.
    evidence=view.get('evidence',{})
    return {'source':'lossless index into current public state; no next-action recommendation',
            'goal_kind':view.get('authorized_goal_kind'),'lifecycle':view.get('lifecycle'),
            'saved_evidence_by_tool':{name:[eid for eid,e in evidence.items() if e.get('source_tool')==name] for name in sorted({e.get('source_tool') for e in evidence.values() if e.get('source_tool')})},
            'saved_expert_roles':sorted(view.get('expert_results',{})),
            'approval_options':view.get('approval_options',[]),
            'operation_statuses':view.get('operations',{}),
            'completion_certificate_ids':sorted(view.get('completion_certificates',{}))}

def chinese_messages(view,schema,variant):
    if variant not in {'chinese','chinese_examples','chinese_facts_examples'}:raise ValueError('unknown Chinese presentation')
    system=CHINESE_PROMPT+('\n'+EXAMPLES if 'examples' in variant else '')
    body={'decision_facts':decision_facts(view),'current_state':view} if variant=='chinese_facts_examples' else view
    return [{'role':'system','content':system+'\n当前必须复制的身份值：'+json.dumps({'task_id':view['task_id'],'state_version':view['state_version']},ensure_ascii=False)+'\nSchema: '+json.dumps(schema,ensure_ascii=False)},
            {'role':'user','content':json.dumps(body,ensure_ascii=False,separators=(',',':'))}]
