"""Auditable business views and LangChain request middleware.

Raw evidence is never changed. An active tool round, including GLM reasoning,
is kept whole. Oversized active rounds end the delegation without another send.
"""
import copy
import json
from langchain.agents.middleware import wrap_model_call, wrap_tool_call
from industrial_agent.budget import BudgetExhausted
from industrial_agent.api_sizing import input_bytes


class ContextBudgetExhausted(BudgetExhausted):
    pass


def device_view(device):
    result = copy.deepcopy(device)
    observations = result.get('observations', [])
    if len(observations) > 3:
        result['observations'] = observations[-3:]
        result['observation_archive'] = {
            'total': len(observations), 'shown': 3,
            'selection': 'latest_three_in_original_order',
            'read': 'read_record(evidence, evidence_id) or read_evidence(evidence_id)',
        }
    return result


def project_current_content(content):
    """Select telemetry in automatic current-state inputs, never source prose."""
    if not isinstance(content, str):
        return content
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return content
    if not isinstance(value, dict):
        return content
    original = copy.deepcopy(value)
    current = value.get('current', value)
    if isinstance(current, dict) and isinstance(current.get('current_device'), dict):
        current['current_device'] = device_view(current['current_device'])
    if isinstance(value.get('state'), dict) and 'asset_id' in value['state'] and 'observations' in value['state']:
        value['state'] = device_view(value['state'])
        if 'observation_archive' in value['state']:
            value['state']['observation_archive']['evidence_id'] = value.get('evidence_id')
    return json.dumps(value, ensure_ascii=False) if value != original else content


def project_coordinator_input(data, *, compact=False):
    """Keep current business state and explicit reads, with references to history."""
    current = data['current']
    last = data.get('last_result')
    last_ref = (last or {}).get('result_ref')
    action_fields = ('action', 'status', 'result_ref', 'business_changes',
                     'no_progress_visits', 'consecutive_rejections')
    history = [{key: row[key] for key in action_fields if key in row}
               for row in current.get('recent_actions', [])
               if not last_ref or row.get('result_ref') != last_ref]
    reports = {role: {key: row[key] for key in ('report_ref', 'status') if key in row}
               for role, row in current.get('reports', {}).items()}
    report_gaps = data.get('report_gaps')
    if report_gaps is None:
        report_gaps = [
            {'role': role, 'report_ref': row['report_ref'], 'status': row['status'],
             'evidence_ids': row.get('evidence_ids', [])[:6], 'gaps': [gap[:240] for gap in row['gaps'][:3]]}
            for role, row in current.get('reports', {}).items() if row.get('report_ref') and row.get('gaps')
        ]
    if last and last.get('action') not in {'read_record', 'read_record_segment'}:
        result = last.get('result')
        if isinstance(result, dict) and result.get('expert_result_accepted') is True:
            last = {key: last[key] for key in action_fields if key in last} | {'result': {
                key: result[key] for key in ('expert_result_accepted', 'role', 'report_ref', 'handoff') if key in result
            }}
    if compact:
        history = []
        reports = {role: row for role, row in reports.items() if row.get('report_ref')}
    navigation = {}
    for key in ('executed_proposal_history', 'unready_proposals', 'historical_certificate_ids'):
        if key in current and not compact:
            navigation[key] = current[key]
    if 'evidence_registry' in current and not compact:
        navigation['evidence_registry'] = current['evidence_registry'][:4]
    if 'evidence_archive' in current:
        navigation['evidence_archive'] = {'total': current['evidence_archive']['total'],
                                          'read': 'read_record(evidence_catalog,cursor,limit)'}
    return {
        'current': {
            **{key: value for key, value in current.items()
               if key not in {'recent_actions', 'reports', 'approval_options', 'pending_question',
                              'evidence_registry', 'evidence_archive', 'executed_proposal_history',
                              'unready_proposals', 'historical_certificate_ids'}},
            **navigation, 'reports': reports, 'recent_actions': history,
        },
        'last_result': last,
        **({'report_gaps': report_gaps} if report_gaps else {}),
        **({'reference_examples': data['reference_examples']} if 'reference_examples' in data and not compact else {}),
        **({'decision_feedback': data['decision_feedback']} if 'decision_feedback' in data else {}),
    }


def project_expert_input(current, role, *, workorder_transition=None):
    """Select role-relevant automatic context; explicit reads use the original records."""
    if workorder_transition is not None:
        return {'public_goal': current['public_goal'], 'goal_kind': current['goal_kind'],
                'workorder_transition': workorder_transition,
                'certificates': {cid: current['certificates'][cid] for cid in workorder_transition['certificate_ids']},
                'reports': {role: report['report_ref'] for role, report in current['reports'].items()
                            if report.get('report_ref')}}
    fields = ('public_goal', 'goal_kind', 'permissions', 'current_requirements', 'simulation_contract')
    view = {key: current[key] for key in fields}
    view['reports'] = {role: {key: report[key] for key in ('report_ref', 'status')}
                       for role, report in current['reports'].items() if report.get('report_ref')}
    view['evidence_registry'] = current['evidence_registry'][:4]
    view['evidence_archive'] = {**current['evidence_archive'], 'next_cursor': len(view['evidence_registry']),
                                'has_more': current['evidence_archive']['total'] > len(view['evidence_registry'])}
    if role == 'knowledge':
        device = current['current_device']
        view['current_device'] = {key: device[key] for key in ('asset_id', 'equipment', 'alarms')}
    else:
        view.update({key: current[key] for key in ('current_device', 'wait_context', 'verified_effects', 'certificates')})
        if role == 'workorder':
            view.update({key: current[key] for key in ('current_workorders', 'workorder_transitions', 'ready_proposals')})
    return view


def validate_pairs(messages):
    pending = set()
    for message in messages:
        role = message['role']
        if role == 'tool':
            identity = message.get('tool_call_id')
            if identity not in pending:
                raise RuntimeError('orphan or duplicate tool result')
            pending.remove(identity)
        else:
            if pending:
                raise RuntimeError('unfinished tool round before next message')
            calls = message.get('tool_calls') or []
            ids = [c['id'] for c in calls]
            if len(set(ids)) != len(ids):
                raise RuntimeError('duplicate tool call identity')
            pending.update(ids)
    if pending:
        raise RuntimeError('model send with unresolved tool calls')


def check_request(messages, body, cap):
    validate_pairs(messages)
    size = input_bytes(messages, body)
    if size > cap:
        raise ContextBudgetExhausted(f'active request {size} bytes exceeds frozen {cap}; no send, no truncation')
    return size


def fit_explicit_records(domain, backend, messages, body, *, compact_coordinator=False):
    """Return fitted messages and their prepared local request, when applicable.

    Calls, tool IDs and required reasoning remain intact. Raw results remain in
    the audit. The replacement is a failed read, never a successful summary.
    """
    cap = domain.rt.meter.config['generation']['api_max_input_bytes']

    def check(rows):
        check_request(rows, body, cap)
        effective = {**body, 'messages': rows}
        if hasattr(backend, 'prepare_request'):
            return backend.prepare_request(effective)
        if hasattr(backend, 'check_context_capacity'):
            backend.check_context_capacity(effective)
        return None

    try:
        return messages, check(messages)
    except BudgetExhausted:
        pass
    fitted = copy.deepcopy(messages)
    if compact_coordinator:
        for message in fitted:
            if message['role'] != 'user':
                continue
            payload = json.loads(message['content'])
            message['content'] = json.dumps(project_coordinator_input(payload, compact=True), ensure_ascii=False)
            break
        if fitted != messages:
            try:
                prepared = check(fitted)
            except BudgetExhausted:
                pass
            else:
                domain.audit('coordinator_context_compacted', reason='initial_preflight_exceeded',
                             reasoning_preserved=True, original_messages=messages, effective_messages=fitted)
                return fitted, prepared
    calls = {c['id']: c['function']['name'] for m in messages for c in m.get('tool_calls', [])}
    changed = False
    for message in reversed(fitted):
        try:
            value = json.loads(message['content'])
        except (ValueError, TypeError, KeyError):
            continue
        if not isinstance(value, dict):
            continue
        if message['role'] == 'tool' and calls.get(message.get('tool_call_id')) in {'read_evidence', 'read_report'}:
            data = value.get('data', {})
            if value.get('success') and isinstance(data, dict):
                kind, identity = ('evidence', data['id']) if 'id' in data else ('report', data.get('report_ref'))
                if identity:
                    message['content'] = json.dumps(domain.oversized_record(kind, identity, data), ensure_ascii=False)
                    changed = True
        elif message['role'] == 'user':
            last = value.get('last_result') or {}
            if last.get('action') == 'read_record' and 'result' in last:
                args = last['arguments']
                if args['kind'] in {'evidence', 'report', 'audit'}:
                    last['result'] = domain.oversized_record(args['kind'], args.get('identity', ''), last['result'])
                    last['status'] = 'read_exceeds_request_capacity'
                    message['content'] = json.dumps(value, ensure_ascii=False)
                    changed = True
            for index, record in enumerate(value.get('supplied_records', [])):
                if isinstance(record, dict) and ('id' in record or 'report_ref' in record):
                    kind, identity = ('evidence', record['id']) if 'id' in record else ('report', record['report_ref'])
                    value['supplied_records'][index] = domain.oversized_record(kind, identity, record)
                    message['content'] = json.dumps(value, ensure_ascii=False)
                    changed = True
        if changed:
            try:
                prepared = check(fitted)
                domain.audit('explicit_read_capacity_feedback', original_messages=messages,
                             effective_messages=fitted, original_delivered=False, reasoning_preserved=True)
                return fitted, prepared
            except BudgetExhausted:
                continue
    # Even a small error does not fit the remaining request. Do not send, drop
    # reasoning, reset a budget, or silently trim another tool round.
    return fitted, check(fitted)


def context_middleware(domain, role):
    @wrap_model_call
    def bounded_context(request, handler):
        # The domain selects current views before they enter Agent state. This
        # hook audits the exact LangChain state, not a separately rebuilt prompt.
        messages = []
        for message in request.messages:
            content = message.content
            if message.type == 'human' or (message.type == 'tool' and message.name == 'sim_read_state'):
                content = project_current_content(content)
            if content != message.content:
                domain.audit('context_projection', role=role, message_id=message.id,
                             original_content=message.content, projected_content=content,
                             policy='latest_three_telemetry_raw_retained')
                message = message.model_copy(update={'content': content})
            messages.append(message)
        domain.audit('langchain_context_boundary', role=role,
                     message_ids=[m.id for m in request.messages],
                     policy='current_view_v2_active_rounds_intact',
                     messages_bytes=len(json.dumps([m.model_dump(mode='json') for m in request.messages], ensure_ascii=False).encode()))
        return handler(request.override(messages=messages))
    return bounded_context


def tool_feedback_middleware(domain, role):
    @wrap_tool_call
    def retain_exact_feedback(request, handler):
        result = handler(request)
        if hasattr(result, 'tool_call_id'):
            domain.audit('agent_tool_feedback', role=role, delegation_id=domain.get_meta('active_delegation'),
                         tool_call_id=result.tool_call_id, content=result.content)
        return result
    return retain_exact_feedback
