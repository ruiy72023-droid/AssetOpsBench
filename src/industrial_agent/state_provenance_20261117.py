"""Candidate source precedence presentation; no routes or authorization inferred."""
import copy
import json
from .normal_prompt_20261117 import chinese_messages

VERSION = 'state_provenance_candidate_v1'
GUIDANCE = '''来源时态规则：current_state是本次规范状态快照。expert_results中的summary/gaps是专家上次报告时的文字，不会因后续批准、执行或反馈而自动更新；其具体生成版本未记录时必须视为未知。摘要中的“等待批准”“未执行”等叙述不能覆盖当前approval_options、proposal、approval、approved_plan、plan_approval、operation_details及实际证据。批准是否有效仍须核对当前方案ID/hash、目标、撤销、依赖及网关检查；不得把摘要或本索引当作批准、执行许可或恢复证明。信息不足时读取实际字段，不猜时序。source_context只标记来源类别，没有推荐动作；原状态和接口完整保留。'''
CANONICAL = ('approval_options', 'proposal', 'approval', 'approved_plan',
             'plan_approval', 'plan_progress', 'operation_details')

def context(view):
    return {
        'version': VERSION,
        'snapshot_identity': {k: copy.deepcopy(view[k]) for k in ('task_id', 'state_version')},
        'current_records': {k: copy.deepcopy(view[k]) for k in CANONICAL if k in view},
        'saved_reports': {role: {
            'source': 'persisted_expert_report',
            'report_state_version': None,
            'report_state_version_status': 'not_recorded_by_this_presentation',
            'updates_with_later_approval_or_execution': False,
            'full_result_ref': copy.deepcopy(result.get('full_result_ref')),
        } for role, result in view.get('expert_results', {}).items()},
        'authorization_inferred': False,
        'next_action_inferred': False,
    }

def messages(view, schema):
    result = chinese_messages(view, schema, 'chinese')
    result[0]['content'] += '\n' + GUIDANCE
    result[-1]['content'] = json.dumps({'source_context': context(view), 'current_state': view},
                                     ensure_ascii=False, separators=(',', ':'))
    return result


from .normal_prompt_20261117 import NormalRuntime

class ProvenanceRuntime(NormalRuntime):
    """Opt-in candidate only; dispatch, tool guards and scoring are inherited."""
    def coordinator_messages(self, original, view, action_schema):
        if self.prompt_variant == VERSION:
            return messages(view, action_schema)
        return super().coordinator_messages(original, view, action_schema)
