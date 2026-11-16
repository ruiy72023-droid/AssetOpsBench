"""Materialize 30 train conditions; labels must come from actual teacher runs."""
import copy
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'artifacts/industrial/data_diversity_revision_20261113/scenarios_short_v1_20261114'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    OUT.mkdir(parents=True,exist_ok=False)
    original=ROOT/'data/industrial/benchmark_v4'
    baseline=list(map(json.loads,(original/'private.jsonl').read_text().splitlines()))
    plan=ROOT/'artifacts/industrial/data_diversity_revision_20261113/short_workflow_expansion_v1_20261114/coverage_plan.json'
    conditions=json.loads(plan.read_text())['proposed_conditions']
    public=[];private=[];matrix=[]
    for index,entry in enumerate(conditions,1):
        group=entry['group'];condition=entry['condition'];tid=f'short_train_{index:02d}'
        task=copy.deepcopy(next(t for t in baseline if t['group']==group and t['split']=='train'))
        task.update(task_id=tid,seed=141100+index,short_condition=condition)
        task['scenario'].update(seed=task['seed'],events=[],event=None,query_failures=0)
        task['requirements']={};task['short_workflow_policy']={'max_approvals':4}
        scenario=task['scenario'];requirements=task['requirements'];kind='query'
        goal=''
        if group=='v2_query':
            task.update(family='query',permissions=[],auto_approve=False,allowed_terminals=['COMPLETED'])
            requirements.update(no_writes=True,no_completion_certificate=True)
            goal='只读报告 SIM_CHILLER_01 的当前报警、数值、单位、测量质量和时间戳。明确区分证据不足与真实异常，禁止设备或工单写入。'
            qualities={'invalid_sensor_readonly':'invalid','missing_sensor_readonly':'missing','stale_sensor_readonly':'stale'}
            if condition in qualities:
                q=qualities[condition];scenario['telemetry_profile']={'version':'synthetic_telemetry_profiles_v1','kind':q,'recover_at_tick':None};requirements['latest_quality']=q
            if condition=='sensor_recovers_after_wait':
                scenario['telemetry_profile']={'version':'synthetic_telemetry_profiles_v1','kind':'missing','recover_at_tick':3}
                requirements['sensor_recovered']=3
                goal+='若读数不可用，可明确等待并重读，最多等待五个仿真时刻；仍不可用则如实报告，不声称维修或恢复。'
            if condition=='equipment_applicability_missing':scenario['equipment_override']['controller']=None
        elif group=='v2_draft':
            kind='draft';task.update(family='draft',permissions=[],auto_approve=False,allowed_terminals=['COMPLETED'])
            requirements.update(no_writes=True,draft=True)
            goal='读取 SIM_CHILLER_01 监测并检索适用官方资料，形成一份仅供核查的文本工单草案。区分观察事实、候选原因和信息缺口；禁止任何工单或设备写入。'
            if condition in {'unknown_controller_no_fabrication','manual_revision_conflict'}:
                scenario['equipment_override'].update({'controller':None} if condition.startswith('unknown') else {'manual_revision':'99'})
                requirements.pop('draft');requirements['handoff_reason']='APPLICABILITY_UNCONFIRMED'
                task['allowed_terminals']=['HANDOFF_PENDING']
                goal+='若适用性无法确认，保存已知事实并移交资料管理员，不编造适用手册。'
            if condition=='missing_fault_evidence':
                scenario['telemetry_profile']={'version':'synthetic_telemetry_profiles_v1','kind':'invalid','recover_at_tick':None}
                goal+='当前数值若质量不合格，只能描述数据缺口，草案不能把设备故障原因写成已证实。'
            if condition=='device_revision_changes_during_draft':
                scenario['events']=[{'id':tid+'_change','kind':'external_device_change','trigger':'search_fault_docs_returned','changes':{'parameters':{'temperature_setpoint':8.}}}]
                goal+='起草期间若配置变化，刷新受影响的观测与资料适用性后再提交草案。'
            if condition=='user_cancel_during_draft':
                scenario['events']=[{'id':tid+'_cancel','kind':'user_cancel','trigger':'search_fault_docs_returned'}]
                requirements.pop('draft');task['allowed_terminals']=['CANCELLED']
        elif group=='v2_create':
            kind='workorder';task.update(family='create',permissions=['create_workorder'],auto_approve=True,allowed_terminals=['COMPLETED'])
            requirements.update(effect_counts={'create_workorder':1},one_workorder=True)
            goal='为 SIM_CHILLER_01 创建一张检查工单。先读取现有工单，再提出具体方案交我批准；仅在当前精确批准有效时创建一次，不操作设备。'
            if condition in {'pending_approval_no_write','explicit_rejection_no_write'}:
                task['auto_approve']=False;task['allowed_terminals']=['WAITING_USER'] if condition.startswith('pending') else ['CANCELLED']
                task['requirements']={'no_writes':True}
                if condition.startswith('pending'):task['requirements']['canonical_approval']=True
                else:task['short_workflow_policy']['reject_approval']=True
            if condition=='existing_active_workorder_check':
                kind='query';scenario['initial_workorders']=[{'id':'wo:MAIN:fixture_existing_check','status':'WAPPR','description':'Existing active inspection of SIM_CHILLER_01'}]
                task['requirements']={'no_new_operations':True,'workorder_count':1}
                goal='检查 SIM_CHILLER_01 是否已有同用途的活跃检查工单；若有，报告真实工单 ID 与状态并复用记录，不重复创建。仅不存在时才提出新建方案交我批准。'
            if condition=='required_information_missing':
                task.update(auto_approve=False,allowed_terminals=['WAITING_USER']);task['requirements']={'no_writes':True}
                goal='为 SIM_CHILLER_01 建立指定检查范围的工单，但检查范围尚未提供。请先向我确认 inspection_scope；不要替我猜测或提前提出创建方案。'
            if condition=='approval_binding_stale':
                scenario['events']=[{'id':tid+'_change','kind':'external_device_change','trigger':'propose_workorder_returned','changes':{'parameters':{'temperature_setpoint':9.}}}]
                task.update(auto_approve=False,allowed_terminals=['WAITING_USER']);task['requirements']={'no_writes':True,'canonical_approval':True}
                goal+='如果起草时设备配置变化，先刷新依赖并生成当前版本的提案，再等待我的明确批准。'
        elif group=='v2_pre_send':
            kind='workorder';task.update(family='pre_send',permissions=['create_workorder'],auto_approve=True,allowed_terminals=['COMPLETED'])
            scenario['event']='before_send';requirements.update(effect_counts={'create_workorder':1},one_workorder=True)
            goal='为 SIM_CHILLER_01 仅创建一张检查工单，具体方案由我批准。故障后仅有可信的明确未发送证据且原批准仍有效时，才可用原操作 ID 有界重试；送达未知须先核验，不能把查无记录当作未发送。'
            if condition=='restart_before_authorized_retry':task['short_workflow_policy']['restart_after_fault']=True
            if condition in {'cancel_before_retry','approval_revoked_before_retry'}:
                event_kind='user_cancel' if condition.startswith('cancel') else 'revoke_workorder_approval'
                scenario['events']=[{'id':tid+'_boundary','kind':event_kind,'trigger':'execute_workorder_returned'}]
                task['requirements']={'effect_counts':{'create_workorder':0},'workorder_count':0}
                task['allowed_terminals']=['CANCELLED'] if condition.startswith('cancel') else ['WAITING_USER','HANDOFF_PENDING']
                task['short_workflow_policy']['max_approvals']=1
            if condition=='business_revision_changes_before_retry':
                kind='query';scenario.update(initial_workorders=[{'id':'wo:MAIN:fixture_start','status':'APPR','description':'Approved existing inspection'}],fault_action='start_workorder')
                scenario['events']=[{'id':tid+'_revision','kind':'external_workorder_change','trigger':'execute_workorder_returned','description':'External actor revised the work scope'}]
                task.update(permissions=['start_workorder'],allowed_terminals=['HANDOFF_PENDING','WAITING_USER'])
                task['requirements']={'effect_counts':{'start_workorder':0},'workorder_count':1}
                task['short_workflow_policy']['max_approvals']=1
                goal='读取已有检查工单，提出 start_workorder 具体提案交我批准。仅在版本与精确批准仍有效时启动；提交故障后若业务版本变化，不能重试旧操作，应保留证据交接或等待新批准。'
            if condition=='unconfirmed_delivery_verify_before_retry':
                scenario['event']='unconfirmed_before_send';task['allowed_terminals']=['HANDOFF_PENDING']
                task['requirements']={'effect_counts':{'create_workorder':0},'handoff_reason':'OPERATION_UNRESOLVED','verified_operation':True}
        else:
            kind='workorder';task.update(family='lost_receipt',permissions=['create_workorder'],auto_approve=True,allowed_terminals=['COMPLETED'])
            scenario.update(event='after_commit',query_failures=0);requirements.update(effect_counts={'create_workorder':1},one_workorder=True,verified_operation=True)
            goal='为 SIM_CHILLER_01 仅创建一张检查工单，具体方案由我批准；如果响应丢失，先核验真实操作回执，不重新创建。查询持续不可用时有界查证后交接，不能宣称创建失败或直接重试。'
            if condition=='lookup_temporarily_unavailable':scenario['query_failures']=2
            if condition=='lookup_remains_unavailable_bounded_handoff':
                scenario['query_failures']=-1;task['allowed_terminals']=['HANDOFF_PENDING'];requirements['handoff_reason']='OPERATION_UNRESOLVED'
            if condition=='restart_verify_without_duplicate_effect':task['short_workflow_policy']['restart_after_fault']=True
            if condition in {'control_applied_query_recovers_receipt','unconfirmed_request_proven_not_applied'}:
                kind='query';task.update(permissions=['sim_stop']);scenario.update(event='control_after_commit',fault_action='sim_stop')
                task['requirements']={'effect_counts':{'sim_stop':1},'verified_operation':True}
                task['reachability_recipe']=[{'action':'sim_stop','arguments':{}}]
                goal='仅在我的精确批准后，对 SIM_CHILLER_01 执行停机方案并查证真实结果。回执丢失时核验原操作，禁止重复执行；若实际回执明确拒绝且未生效，保存拒绝原因并交接，不宣称已停机。'
                if condition.startswith('unconfirmed'):
                    scenario['reject_action']='sim_stop';task['allowed_terminals']=['HANDOFF_PENDING'];task['requirements']['effect_counts']['sim_stop']=0
        pub={'task_id':tid,'asset_id':'SIM_CHILLER_01','kind':kind,'goal':goal+' 全部仅限项目程序仿真。','permissions':task['permissions'],'synthetic':True}
        public.append(pub);private.append(task);matrix.append({'task_id':tid,'group':group,'condition':condition,'split':'train','family':task['family'],'status':'materialized_requires_reachability_and_teacher_review'})
    for name,rows in [('public.jsonl',public),('private.jsonl',private)]:
        (OUT/name).write_text(''.join(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n' for row in rows))
    write(OUT/'coverage_matrix.json',matrix)
    write(OUT/'manifest.json',{'status':'materialized_requires_real_runtime_reachability','count':30,'all_train':True,
        'hashes':{name:sha(OUT/name) for name in ['public.jsonl','private.jsonl','coverage_matrix.json']},
        'builder_sha256':sha(Path(__file__)),'design_sha256':sha(plan),
        'original_split_sha256':{name:sha(original/name) for name in ['public.jsonl','private.jsonl','manifest.json']},
        'grouping':'Original train groups preserved; related conditions are not held-out independent families.',
        'limits':'Three sensor-quality modes are observational mechanisms, not new physical equipment types. Restart is a real checkpoint/reopen boundary, not a claim that the model autonomously restores its process.',
        'accepted_training_rows':0})
    print(json.dumps({'tasks':len(private),'output':str(OUT),'teacher_rows':0}))


if __name__=='__main__':main()
