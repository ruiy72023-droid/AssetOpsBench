"""Separate saved narrative from live records, without rewriting either source."""
import copy
import json

VERSION = 'current_records_historical_reports_v1'
GUIDANCE = '''current_state是当前规范状态。historical_expert_reports是历史报告区，summary和gaps原文只描述报告生成时的上下文；其中等待批准、未执行、缺少资料等叙述不是当前状态断言。当前批准/撤销/失效以current_state的proposal、approval、approval_options及网关检查为准；历史报告不能授予或撤销权限。历史证据可支持诊断，但恢复和结束仍须按用户目标核对当前实际证据。historical_expert_result_read也是按引用读取的历史结果，不是当前事实更新。报告版本unknown时不得猜测。不要因历史报告提到缺口而忽略其他角色或后续已取得的证据。'''
NARRATIVE = ('summary', 'gaps')

def partition(view, report_versions=None):
    current = copy.deepcopy(view)
    history = {}
    for role, report in current.get('expert_results', {}).items():
        narrative = {key: report.pop(key) for key in NARRATIVE if key in report}
        if not narrative:
            continue
        history[role] = {
            'record_type': 'historical_expert_report_not_current_status',
            'recorded_at_state_version': (report_versions or {}).get(role),
            'version_status': 'recorded' if role in (report_versions or {}) else 'unknown',
            **narrative,
        }
        report['historical_narrative_ref'] = {'section': 'historical_expert_reports', 'role': role}
    payload = {'presentation_version': VERSION, 'current_state': current,
               'historical_expert_reports': history}
    supplement = current.get('context_supplement')
    if supplement and supplement.get('source') == 'saved_actual_expert_result':
        payload['historical_expert_result_read'] = current.pop('context_supplement')
    return payload

def restore(payload):
    """Lossless presentation check, not a state update."""
    view = copy.deepcopy(payload['current_state'])
    for role, report in payload['historical_expert_reports'].items():
        view['expert_results'][role].pop('historical_narrative_ref')
        view['expert_results'][role].update({k: report[k] for k in NARRATIVE if k in report})
    if 'historical_expert_result_read' in payload:
        view['context_supplement'] = copy.deepcopy(payload['historical_expert_result_read'])
    return view

def report_versions(store, view):
    """Find when the exact current report was last installed from saved snapshots.

    Reinstalling an identical report has no distinguishable content transition;
    do not invent a newer generation time. This is a recorded snapshot version,
    not a model context or business object revision.
    """
    from .state.store import digest
    wanted = {role: r.get('full_result_ref', {}).get('result_hash')
              for role, r in view.get('expert_results', {}).items()}
    versions = {}; previous = {}
    for row in store.connection.execute(
            'SELECT state_version,payload_json FROM task_events WHERE task_id=? AND state_version<=? ORDER BY seq',
            (view['task_id'], view['state_version'])):
        snapshot = json.loads(row[1]).get('snapshot', {})
        for role, result in snapshot.get('expert_results', {}).items():
            identity = digest(result)
            if identity != previous.get(role) and identity == wanted.get(role):
                versions[role] = row[0]
            previous[role] = identity
    return versions

def messages(view, schema, versions=None):
    from .normal_prompt_20261117 import chinese_messages
    result = chinese_messages(view, schema, 'chinese')
    result[0]['content'] += '\n' + GUIDANCE
    result[-1]['content'] = json.dumps(partition(view, versions), ensure_ascii=False, separators=(',', ':'))
    return result
