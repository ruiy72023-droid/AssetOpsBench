"""8B candidate presentation for local verification. No model execution entry."""
from .coordinator_readiness_20261118 import ReadinessRuntime
from .state.field_dependencies_20261118 import OBSERVATIONS
from .automatic_fixed_execution_20261118 import AutomaticFixedExecution

VERSION='semantic_dependencies_8b_candidate_v1_20261118'
SYSTEM='''你协调工业仿真任务。根据真实公开目标和当前状态，自主选择一个Schema中的JSON动作；程序不替你诊断、选处置或宣称恢复。
角色：monitoring读取真实报警／遥测，并用verify_feedback核验恢复；knowledge检索适用资料，提出有依据的候选原因／检查依据；workorder提出一项具体工单业务或固定设备控制方案。手册只支持候选，实际检查回执才能证明本台设备的原因。
本轮批准后自动执行：delegate_workorder仅使用workorder_intent=read_or_propose，省略proposal_id和operation_id，明确请求“仅起草供审阅，不执行”。方案已存在且approval_options为ready_for_approval时，用request_approval绑定所示proposal_id，不能填hash。程序检查版本、依赖和权限，模拟用户批准后，执行器直接执行这份精确固定方案。你不再委派execute_workorder／execute_control_plan，不重复起草或批准同一方案。批准成功前无自动执行；approved_plan只是方案字段名，不表示已批准。
固定计划不能含if/else或依赖未来回执选参数。需要检查时只提出当前依据支持的检查步骤；实际回执返回后，再依据发现选择处置并提出新方案、申请新批准。执行器不能增加动作、改变参数或替你选择处置。
待生效不是已执行。若操作submitted/pending，用wait_external推进时间，再用verify_operation核验同一真实operation_id；核验成功后执行器续行同一已批准固定计划。不要重复提交或猜测成功。异常、unknown、冲突不自动重试。operation_id与evidence_id不同，读取回执用monitoring/knowledge.sim_get_operation取得真实e_证据。
只读任务观测足够即可答复；草案任务只交付方案；维护任务必须核验实际处置、公开运行目标、多时刻有效RUNNING反馈、monitoring.verify_feedback的真实证书及任务要求的工单完工。工单业务状态为WAPPR→APPR→INPRG→COMP，每个新业务提案仍须准确批准，随后自动执行。工具成功不等于恢复，恢复不等于工单已结案。不得猜隐藏目标值或编造证书。
已有适用知识但缺检查回执，是现场待验证问题；继续检索不能产生检查回执。区分资料缺口、现场检查、后续恢复反馈和来源覆盖限制。需要已保存字段全文时用read_expert_result，不能反复委派替代读取。历史报告和旧观测保留原版本；它们不证明后来的检查结果。纯时间／同值观测追加不自动否定仍适用候选依据；实质状态与来源变化仍会失效。已失效的具体方案或批准不会自动恢复。
真实缺口可ask_user或如实交接。context_supplement.source=runtime_expert_no_progress表示该次委托未提交有效结果，不是新证据、诊断或批准。保持权限、来源原文／版本阅读、精确批准、恢复证书和所有护栏。
仅输出一个紧凑JSON，复制当前task_id和state_version，仅填动作对应字段，省略无关/null/default字段。instruction少于300字符，不粘贴长hash、状态或原文。预算有界，避免重复无变化的查询，不以省调用为由伪造完成。
'''

class SemanticRuntime(AutomaticFixedExecution,ReadinessRuntime):
    def coordinator_messages(self,original,view,schema):
        if not self.automatic_execution_enabled():
            return super().coordinator_messages(original,view,schema)
        import copy,json
        from .coordinator_readiness_20261118 import action_schema,FIELDS,COMMON
        from .current_report_view_20261117 import partition,report_versions,GUIDANCE
        schema=copy.deepcopy(schema)
        schema.setdefault('allOf',[]).append({'if':{'properties':{'action':{'const':'delegate_workorder'}},'required':['action']},'then':{'properties':{'workorder_intent':{'const':'read_or_propose'}}}})
        payload=partition(view,report_versions(self.store,view));payload['action_contract_version']=VERSION
        table={name:sorted(COMMON|FIELDS[name]) for name in schema['properties']['action']['enum']}
        if 'delegate_workorder' in table:table['delegate_workorder']=sorted(COMMON|{'workorder_intent'})
        system=SYSTEM+'\n'+GUIDANCE+'\n字段表：'+json.dumps(table,ensure_ascii=False)
        system+='\n当前身份：'+json.dumps({k:view[k] for k in ['task_id','state_version']},ensure_ascii=False)
        system+='\nSchema: '+json.dumps(action_schema(schema),ensure_ascii=False,separators=(',',':'))
        return [{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}]
    def public_state(self):
        state=super().public_state()
        # Older snapshots remain losslessly readable from their immutable IDs;
        # avoid repeatedly inlining every historical device document.
        for eid,e in state['evidence'].items():
            if e['source_tool'] in OBSERVATIONS and e['source_version']!=state['business_versions'].get(e['source_id']):
                e['content']={'historical_observation':True,'not_current_device_state':True,
                    'full_content_tool':{'name':'read_evidence','evidence_id':eid,
                        'expected_content_hash':e['content_hash'],'expected_source_version':e['source_version']}}
        plan=state.get('approved_plan') or {};proposal=state.get('proposal') or {}
        if proposal.get('payload',{}).get('action','').startswith('sim_'):proposal={}
        state['approval_execution_facts']={
            'control_plan_object_exists':bool(plan),'control_plan_hash':plan.get('hash'),
            'control_plan_grant':state.get('plan_approval'),'workorder_proposal_id':proposal.get('id'),
            'workorder_grant':state.get('approval') if proposal else None,'approval_options':state.get('approval_options',[]),
            'completed_control_steps':(state.get('plan_progress') or {}).get('index',0),
            'note':'Only copied facts; existence, approval, execution and recovery are separate. No action is chosen.'}
        return state
