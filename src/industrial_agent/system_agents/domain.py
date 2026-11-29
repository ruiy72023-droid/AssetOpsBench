"""Business service facade. The legacy model/agent loops are explicitly disabled."""
from __future__ import annotations
import copy
import json
import sqlite3
import threading
import os
import uuid
from pathlib import Path
from jsonschema import Draft202012Validator
from industrial_agent.semantic_runtime_8b_20261118 import SemanticRuntime
from industrial_agent.runtime import Runtime, TOOLS
from industrial_agent.schemas import Action, ExpertResult
from industrial_agent.state.protocol import record_evidence, business_changed, merge_expert
from industrial_agent.state.field_dependencies_20261118 import decision_guard, guard_key, applicability_key, applicability_guard
from industrial_agent.state.store import digest, Conflict
from industrial_agent.expert_context import require_reviewed_sources, evidence_navigation
from industrial_agent.decision_contract import approval_options
from industrial_agent.approval_checks_20261118 import validate_pending
from industrial_agent.provider import UsageUnverified
from industrial_agent.audit import stamp
from . import VERSION
from .completion import maintenance_completion, public_target_gap, valid_recovery_certificates
from .context import device_view
from .sources import SourceDelivery
from .contracts import ToolContractError
from industrial_agent.budget import BudgetExhausted
from industrial_agent.decision_contract import compact_error
from industrial_agent.state.inspection_facts import register_receipt, checked_inspection
from industrial_agent.schemas import Hypothesis
from industrial_agent.environment.simulator import (
    RECOVERY_WINDOW_SAMPLES, feedback_window_complete, qualifying_recovery_sample, valid_running_feedback, verify_recovery,
)
from .workorders import matches_draft, require_current_draft, transitions_for_task


class UserStop(RuntimeError):
    pass


class EngineeringStop(RuntimeError):
    """An operator engineering stop is distinct from a user-requested stop."""


class NoProgress(BudgetExhausted):
    """Known quality failure, never an unknown effect or engineering stop."""


class UnknownOperationResult(RuntimeError):
    pass


class DomainEngine(SemanticRuntime):
    """Reuse domain operations, never the historical coordinator/expert runner."""
    def run(self):
        raise RuntimeError('Use SystemAgents graph; legacy run is disabled')

    def expert(self, *args, **kwargs):
        raise RuntimeError('Use standard LangChain expert; legacy expert loop is disabled')

    def maintenance_completion(self, state, device=None):
        return maintenance_completion(self, state, device)

    def finish_task(self, state, *, source='coordinator'):
        if state['lifecycle'] == 'COMPLETED':
            return state
        if self.spec['kind'] != 'maintenance':
            return super().finish_task(state)
        missing, proof = self.maintenance_completion(state)
        if missing:
            raise ToolContractError('MAINTENANCE_COMPLETION_PENDING',
                                    'Actual maintenance completion conditions are still open.',
                                    missing_conditions=missing)
        if (self.sim.public_state(state['asset_id'])['_rev'] != proof['device_revision']
                or (self.wo.read(proof['workorder_id']) or {}).get('_rev') != proof['workorder_revision']):
            raise Conflict('business revision changed while verifying completion')
        return self.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
            event_kind='maintenance_finished', lifecycle='COMPLETED',
            outcome={'maintenance_completion': {'source': source, **proof}})

    def save_workorder_proposal(self, state, proposal, transition):
        if transition is None:
            return super().save_workorder_proposal(state, proposal, transition)
        if transition['goal_version'] != state['goal_version'] or not matches_draft(transition, proposal):
            raise ToolContractError('WORKORDER_TRANSITION_CHANGED', 'Draft target or version changed.',
                                    current_transition=transition)
        reference = DomainSession.proposal_reference(proposal)
        target = proposal['target_id']
        handoff = {**reference, 'workorder_id': target, 'asset_id': state['asset_id'],
                   'goal_version': state['goal_version'], 'action': transition['transition'],
                   'status': transition['status'], 'revision': transition['revision'],
                   'receipt_refs': transition['receipt_refs'],
                   'certificate_id': proposal['payload']['arguments'].get('certificate_id')}
        node_id = 'proposal:' + proposal['hash']
        nodes = [n for n in state['plan_nodes'] if n['id'] != node_id]
        nodes.append({'id': node_id, 'action': 'verified_workorder_transition',
                      'business_versions': {target: proposal['expected_rev']} if target else {},
                      'goal_version': state['goal_version'], 'proposal_hash': proposal['hash'],
                      'status': 'ready', 'workorder_handoff': handoff})
        self.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
            event_kind='workorder_draft_and_handoff', proposal=proposal, approval=None, plan_nodes=nodes)
        return handoff

    def approve_pending(self, message='批准当前精确方案', *, cancel=False):
        # Grant and execution are separate durable graph nodes.
        return Runtime.approve_pending(self, message, cancel=cancel)


class DomainSession(SourceDelivery):
    def __init__(self, run_id, *, rag=None, providers=None):
        self.rt = DomainEngine(run_id, rag=rag, providers=providers)
        # LangChain's ToolNode uses a worker thread even at concurrency one.
        # The graph and this lock serialize all use of the shared business session.
        self.lock = threading.RLock()
        self.rt.store.connection.close()
        connection = sqlite3.connect(self.rt.store.path, isolation_level=None, timeout=30,
                                     check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        connection.execute('PRAGMA journal_mode=DELETE')
        connection.execute('PRAGMA synchronous=FULL')
        self.rt.store.connection = connection
        self.rt.store.system_domain_policy = VERSION
        self.root = self.rt.env.root
        self.audit_path = self.root / 'system_agent_audit.jsonl'
        scope_path = self.root / 'system_operation_scope.json'
        self.case_root = Path(json.loads(scope_path.read_text())['case']) if scope_path.exists() else None
        self.meta = sqlite3.connect(self.root / 'system_agent_journal.sqlite', check_same_thread=False)
        self.meta.execute('PRAGMA synchronous=FULL')
        self.meta.execute('CREATE TABLE IF NOT EXISTS journal (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.meta.execute('CREATE TABLE IF NOT EXISTS source_snapshots (identity TEXT PRIMARY KEY, record_json TEXT NOT NULL, record_hash TEXT NOT NULL)')
        self.meta.commit()
        self.reviewed = set()
        self.delivered_reports = set()
        self.produced = set()
        self.accepted = None
        self.context_versions = {}
        self.advertised_sources = {}
        self.last_blocker = self.get_meta('last_blocker', None)

    def get_meta(self, key, default=None):
        row = self.meta.execute('SELECT value FROM journal WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put_meta(self, key, value):
        with self.meta:
            self.meta.execute('INSERT OR REPLACE INTO journal VALUES (?,?)', (key, json.dumps(value, ensure_ascii=False)))

    def audit(self, kind, **data):
        identity = uuid.uuid4().hex
        record = {'id': identity, 'at': stamp(), 'kind': kind, 'protocol': VERSION, **data}
        paths = [self.audit_path]
        if self.case_root:
            paths.append(self.case_root / 'system_agent_audit.jsonl')
        for path in paths:
            with path.open('a') as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
                stream.flush();os.fsync(stream.fileno())
        return identity

    def check_stop(self):
        paths = [self.root / 'STOP_REQUESTED.json', self.root / 'USER_STOP.json']
        if self.case_root:
            paths.append(self.case_root.parent / 'STOP_REQUESTED.json')
        for path in paths:
            if path.exists():
                try:
                    marker = json.loads(path.read_text())
                except (ValueError, OSError) as error:
                    raise EngineeringStop('unreadable stop marker: ' + str(path)) from error
                if not isinstance(marker, dict):
                    raise EngineeringStop('invalid stop marker: ' + str(path))
                if marker.get('classification') == 'engineering_stop' or marker.get('kind') == 'operator_engineering_stop':
                    raise EngineeringStop('operator engineering stop marker: ' + str(path))
                raise UserStop('user stop marker: ' + str(path))
        if self.rt.state()['budget']['unknown_usage_calls']:
            raise UsageUnverified('unreconciled task usage blocks new calls')
        projected = self.rt.state()['operations']
        actual = {row['operation_id']: row['status'] for row in self.rt.store.connection.execute(
            'SELECT operation_id,status FROM operations WHERE task_id=?', ('task',))}
        unknown = sorted({oid for oid, status in [*projected.items(), *actual.items()] if status == 'unknown'})
        if unknown:
            raise UnknownOperationResult('unknown operation effects; stop without retry: ' + ','.join(unknown))
        if actual != projected:
            raise Conflict('operation ledger and task projection disagree')

    def bootstrap(self, public):
        self.rt.bootstrap_task(public['goal'], public['kind'], public['permissions'], structured_intent={
            'asset_id': public['asset_id'], 'goal': public['goal'], 'kind': public['kind'],
            'constraints': ['synthetic_only']})
        self.audit('task_initialized', public=public)
        self.rt.event('system_protocol', protocol=VERSION)

    def observe_context(self):
        """Publish actual application reads before binding a new report.

        This is disclosed system-provided context, never credited as a model's
        monitoring choice, search, inspection, or recovery verification.
        """
        rt = self.rt
        device = rt.sim.public_state(rt.state()['asset_id'])
        versions = {device['asset_id']: device['_rev'],
                    device['asset_id'] + ':configuration': str(device['configuration_version']),
                    guard_key(device['asset_id']): decision_guard(device),
                    applicability_key(device['asset_id']): applicability_guard(device)}
        for key, value in versions.items():
            if value is not None and rt.state()['business_versions'].get(key) != str(value):
                business_changed(rt.store, 'task', key, str(value))
        identity = digest(device)
        if self.get_meta('context_device_hash') != identity:
            record_evidence(rt.store, 'task', 'runtime_context_observation', device['asset_id'],
                            device['_rev'], device)
            self.put_meta('context_device_hash', identity)
            self.audit('application_current_read', content=device, model_tool_call=False)
        return device

    def snapshot(self):
        device = self.observe_context()
        self.register_applied_receipts()
        state = self.rt.state()
        response = self.rt.wo.client.post('_find', json={'selector': {'assetnum': state['asset_id']}})
        response.raise_for_status()
        workorder_documents = response.json()['docs']
        workorders = [{k: w[k] for k in ('_id', '_rev', 'status', 'assetnum') if k in w}
                      for w in workorder_documents]
        for workorder in workorders:
            identity, revision = workorder['_id'], workorder['_rev']
            if state['business_versions'].get(identity) != revision:
                state = business_changed(self.rt.store, 'task', identity, revision)
        actions = []
        pending_inspections = set()
        for op in self.rt.store.connection.execute('SELECT * FROM operations WHERE task_id=? ORDER BY rowid', ('task',)):
            if op['status'] in {'pending', 'submitted'} and json.loads(op['payload_json'])['action'] == 'sim_inspect':
                pending_inspections.add(op['operation_id'])
            if op['status'] == 'succeeded':
                receipt = json.loads(op['receipt_json'] or '{}')
                evidence = next((e for e in state['evidence'].values() if e['source_tool'] == 'sim_get_operation' and e['source_id'] == op['operation_id']), None)
                actions.append({'operation_id': op['operation_id'], 'action': receipt.get('action'),
                                'target_id': op['target_id'], 'inspection_result': receipt.get('inspection_result'),
                                'execution_status': receipt.get('execution_status'),
                                'evidence_id': evidence['id'] if evidence else None,
                                'verified_fact': checked_inspection(self.rt.store, state, evidence) if evidence else None})
        proposals = []
        for kind, obj, grant in [('workorder', state.get('proposal'), state.get('approval')),
                                 ('control_plan', state.get('approved_plan'), state.get('plan_approval'))]:
            if not obj:
                continue
            relevant = [o for o in self.rt.store.connection.execute('SELECT * FROM operations')
                        if o['logical_step_key'].startswith(obj['hash'] + ':') or
                        o['logical_step_key'] == 'workorder:' + obj.get('id', '')]
            executed = bool(relevant) and all(o['status'] == 'succeeded' for o in relevant)
            if kind == 'control_plan':
                executed = executed and (state.get('plan_progress') or {}).get('index', 0) >= len(obj['steps'])
            proposals.append({'kind': kind, 'proposal_id': self.proposal_reference(obj)['proposal_id'],
                'hash': obj['hash'], 'payload': obj.get('payload', obj.get('steps')), 'executed': executed,
                'target_id': obj.get('target_id'),
                'grant': grant, 'detail_ref': {'kind': 'proposal', 'identity': obj['hash']}})
        certificates = state.get('completion_certificates', {})
        live_certificates = valid_recovery_certificates(self.rt, state, require_active=False)
        workorder_transitions = transitions_for_task(self.rt, state, workorder_documents, live_certificates)
        options = approval_options(state)
        for option in options:
            if option['kind'] == 'control':
                option['proposal_id'] = 'plan_' + option['proposal_hash']
        for proposal in proposals:
            option = next((o for o in options if o['proposal_hash'] == proposal['hash']), {})
            if proposal['kind'] == 'workorder' and not proposal['executed']:
                draft = state['proposal']
                matching = next((row for row in workorder_transitions if matches_draft(row, draft)), None)
                if matching is None or matching['missing_prerequisites']:
                    option.update(status='stale', issue='A current task workorder transition must match the draft and its prerequisites.')
                else:
                    reference = self.proposal_reference(draft)
                    matching['draft_refs'].append(reference)
                    if option.get('status') == 'ready_for_approval':
                        matching['ready_proposal_refs'].append(reference)
            proposal['submission_status'] = 'already_executed' if proposal['executed'] else option.get('status', 'not_validated')
            proposal['validation_issue'] = option.get('issue')
            proposal['proposal_ref'] = {'proposal_id': proposal['proposal_id'], 'proposal_hash': proposal['hash']}
        ready_proposals = [p for p in proposals if p['submission_status'] == 'ready_for_approval' and not p['executed']]
        history = self.get_meta('executed_proposal_history', {})
        for entry in history.values():
            ref = entry['proposal_ref']
            if ref['proposal_id'] == 'control_plan':
                ref['proposal_id'] = 'plan_' + ref['proposal_hash']
        for p in proposals:
            if p['executed']:
                history.setdefault(p['hash'], {'kind': p['kind'], 'proposal_ref': p['proposal_ref'],
                    'status': 'already_executed', 'receipts': self.receipt_refs(p['hash'])})
        self.put_meta('executed_proposal_history', history)
        missing = []
        if self.rt.spec['kind'] == 'maintenance' and state['lifecycle'] == 'RUNNING':
            missing, _ = self.rt.maintenance_completion(state, device)
        registry = self.read_evidence_catalog(limit=16)
        reports = {role: {'summary': result['summary'], 'evidence_ids': result['evidence_ids'],
                         'gaps': result.get('gaps', []), 'report_ref': self.get_meta('latest_report_refs', {}).get(role),
                         'handoff': self.get_meta('latest_handoffs', {}).get(role),
                         'status': next((n['status'] for n in state['plan_nodes'] if n['id'] == 'expert:' + role), 'unknown')}
                   for role, result in state['expert_results'].items()}
        current_device = device_view({k: device[k] for k in ('asset_id', '_rev', 'operating_mode', 'parameters', 'alarms', 'equipment', 'observations', 'simulation_time')})
        source = next((e for e in state['evidence'].values() if e['source_tool'] == 'runtime_context_observation'
                       and e['source_id'] == device['asset_id'] and e['source_version'] == device['_rev']), None)
        if source and 'observation_archive' in current_device:
            current_device['observation_archive']['evidence_id'] = source['id']
        wait = self.wait_context(device)
        current_requirements = {
            'recovery': {
                'qualifying_distinct_samples': len({s['timestamp'] for s in device['observations'][-RECOVERY_WINDOW_SAMPLES:]
                                                   if qualifying_recovery_sample(s)}),
                'required_samples': RECOVERY_WINDOW_SAMPLES,
                'window_complete': feedback_window_complete(device),
                'window_qualifies': verify_recovery(device),
                'can_collect_more_samples': wait['can_collect_recovery_samples'],
                'valid_certificate_ids': list(live_certificates),
                'observation_evidence_id': source['id'] if source else None,
            },
            'inspection': {
                'low_flow_observed_while_running': (wait['operating_mode'] == 'RUNNING'
                    and wait['latest_observation_valid'] and isinstance(wait['latest_flow'], (int, float))
                    and wait['latest_flow'] < 80),
                'applied_receipts': [{key: effect[key] for key in ('operation_id', 'evidence_id', 'verified_fact')}
                                     for effect in actions if effect['action'] == 'sim_inspect' and effect['evidence_id']],
                'can_wait_for_pending_inspection': any(
                    op['operation_id'] in pending_inspections for op in wait['pending_operations']),
            },
            'operations_requiring_verification': wait['cached_operations_requiring_verification'],
        }
        plan_needed = self.rt.spec['kind'] == 'draft' or (self.rt.spec['kind'] == 'maintenance'
            and any(action.startswith('sim_') for action in state['permissions'])
            and not wait['pending_operations'] and not wait['cached_operations_requiring_verification']
            and (public_target_gap(state, device) is not None or device['operating_mode'] != 'RUNNING'
                 or (not verify_recovery(device) and not wait['can_collect_recovery_samples'])))
        return {'public_goal': state['goal'], 'goal_kind': self.rt.spec['kind'], 'permissions': state['permissions'],
                'current_device': current_device,
                'current_workorders': workorders, 'verified_effects': actions, 'proposals': proposals,
                'ready_proposals': ready_proposals, 'executed_proposal_history': [
                    {k: v for k, v in h.items() if k != 'receipts'} | {'execution_receipt_refs': [
                        {k: v for k, v in receipt.items() if k != 'receipt'} for receipt in h['receipts']]}
                    for h in history.values()],
                'approval_options': [o for o in options if not any(p['proposal_id'] == o['proposal_id'] and p['executed'] for p in proposals)],
                'reports': reports, 'certificates': live_certificates,
                'historical_certificate_ids': sorted(set(certificates) - set(live_certificates)),
                'public_goal_missing_conditions': missing,
                'evidence_registry': registry['entries'],
                'evidence_archive': {**registry['page'], 'read': 'read_evidence_catalog(cursor,limit)'},
                'recent_actions': self.get_meta('recent_actions', []), 'last_blocker': self.last_blocker,
                'pending_question': state.get('pending_question'), 'lifecycle': state['lifecycle'],
                'simulation_contract': self.rt.public_state()['project_simulation_contract'],
                'wait_context': wait, 'current_requirements': current_requirements,
                'workorder_transitions': workorder_transitions, 'can_delegate_plan': plan_needed,
                'application_current_state_provided': True}

    def coordinator_view(self):
        value = self.snapshot()
        value['evidence_archive']['read'] = 'read_record(evidence_catalog,cursor,limit)'
        proposals = value.pop('proposals')
        value['unready_proposals'] = [p for p in proposals if not p['executed'] and p['submission_status'] != 'ready_for_approval']
        return value

    def workorder_transition(self, workorder_id=None, *, expected=None):
        rows = self.snapshot()['workorder_transitions']
        row = next((item for item in rows if item['workorder_id'] == workorder_id), None)
        wrong_version = row and expected and any(row[key] != expected[key]
            for key in ('goal_version', 'transition', 'revision'))
        if row is None or wrong_version or row['missing_prerequisites'] or row['ready_proposal_refs']:
            raise ToolContractError('WORKORDER_TRANSITION_UNAVAILABLE',
                'Use the current workorder transition or its ready draft.',
                workorder_id=workorder_id, current_transition=row, workorder_transitions=rows)
        return row

    def require_device_plan(self):
        snap = self.snapshot()
        if not snap['can_delegate_plan']:
            raise ToolContractError('DEVICE_PLAN_UNAVAILABLE',
                'Use the available workorder, verification or recovery tools for the current state.',
                workorder_transitions=snap['workorder_transitions'],
                current_requirements=snap['current_requirements'])
        return snap

    def draft_catalog(self):
        snap = self.coordinator_view()
        return {k: snap[k] for k in ('ready_proposals', 'executed_proposal_history', 'unready_proposals')}

    @staticmethod
    def proposal_reference(proposal):
        return {'proposal_id': proposal.get('id', 'plan_' + proposal['hash']),
                'proposal_hash': proposal['hash']}

    def proposal_handoff(self):
        drafts = [p for p in self.snapshot()['ready_proposals'] if p['hash'] in self.produced]
        if drafts:
            return {'kind': 'draft_prepared', 'proposal_ref': drafts[0]['proposal_ref'],
                    'business_effect_applied': False, 'next_actor': 'coordinator',
                    'message': '真实草案已准备，等待协调者提交精确审批；本次尚未创建工单或执行设备操作。'}
        return {'kind': 'advice_only', 'proposal_ref': None, 'business_effect_applied': False,
                'next_actor': 'coordinator',
                'message': '这是专家报告或处置建议，尚无本次可提交审批的草案；如需处置，应先委派计划专家准备草案。'}

    def register_applied_receipts(self):
        for op in self.rt.store.connection.execute("SELECT * FROM operations WHERE status='succeeded'").fetchall():
            if op['target_type'] != 'device':
                continue
            receipt = json.loads(op['receipt_json'] or '{}')
            if receipt.get('asset_id') != self.rt.state()['asset_id']:
                # Workorder receipts have a different schema and are not
                # inspection evidence. Their authoritative records stay intact.
                continue
            old = any(e['source_tool'] == 'sim_get_operation' and e['source_id'] == op['operation_id']
                      for e in self.rt.state()['evidence'].values())
            evidence = register_receipt(self.rt.store, 'task', receipt)
            if not old:
                self.audit('application_receipt_registered', operation_id=op['operation_id'],
                           evidence_id=evidence['id'], model_tool_call=False,
                           source='gateway_verified_operation_receipt')

    def begin_expert(self, role):
        device = self.observe_context()
        self.reviewed, self.produced, self.accepted = set(), set(), None
        self.advertised_sources = {}
        self.delivered_reports = set()
        self.put_meta('active_role', role)
        self.put_meta('active_delegation', uuid.uuid4().hex)
        self.put_meta('delegation_report_status', {'accepted': False, 'status': 'not_submitted', 'proposal_eligible': False})
        self.rt.store.system_produced_hashes = self.produced
        self.rt.store.system_accepted_hashes = set()
        self.context_versions = {}
        if role == 'monitoring':
            self.context_versions[guard_key(device['asset_id'])] = decision_guard(device)
        if role == 'knowledge':
            self.context_versions[applicability_key(device['asset_id'])] = applicability_guard(device)
        self.audit('delegation_started', role=role)

    def tools(self, role):
        # The domain role whitelist is enforced again below, independent of prompts.
        tools = [s for s in self.rt.expert_tools(role)
                 if s['function']['name'] not in {'execute_workorder', 'execute_control_plan'}]
        for spec in tools:
            fn = spec['function']
            if fn['name'] == 'read_evidence':
                fn['description'] = 'Read a complete original using the opaque source_ref returned in read_reference. Hashes are validated by the service.'
                fn['parameters'] = {'type': 'object', 'properties': {'source_ref': {'type': 'string', 'pattern': '^src_[0-9a-f]{32}$'}},
                                    'required': ['source_ref'], 'additionalProperties': False}
            if fn['name'] == 'submit_expert_result':
                fn['parameters']['properties']['historical_report_refs'] = {'type': 'array', 'items': {'type': 'string'},
                    'description': 'Accepted report references actually delivered here, used only as historical background. New assertions require original evidence.'}
        tools.extend([{'type': 'function', 'function': {'name': 'read_report', 'description': 'Read an immutable accepted expert report as background; not an original-source read.',
                      'parameters': {'type': 'object', 'properties': {'report_ref': {'type': 'string'}}, 'required': ['report_ref'], 'additionalProperties': False}}},
                      {'type': 'function', 'function': {'name': 'read_evidence_catalog',
                      'description': 'List source metadata and published read_reference values, newest first. Pass a published source_ref to read_evidence to read the original.',
                      'parameters': {'type': 'object', 'properties': {'cursor': {'type': 'integer', 'minimum': 0},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50}}, 'additionalProperties': False}}},
                      {'type': 'function', 'function': {'name': 'read_record_segment', 'description': 'Read a version-bound range advertised by an oversized explicit record. Offsets count Unicode characters.',
                      'parameters': {'type': 'object', 'properties': {'kind': {'type': 'string', 'enum': ['evidence', 'report', 'audit']}, 'identity': {'type': 'string'},
                        'offset': {'type': 'integer', 'minimum': 0}, 'max_bytes': {'type': 'integer', 'minimum': 4, 'maximum': 8192}, 'expected_record_hash': {'type': 'string'}},
                        'required': ['kind', 'identity', 'expected_record_hash'], 'additionalProperties': False}}}])
        return tools

    @staticmethod
    def preflight_steps(mode, steps):
        for i, step in enumerate(steps):
            action = step['action']
            if action in {'sim_inspect', 'sim_maintenance', 'sim_set_parameter'} and mode != 'STOPPED':
                raise ValueError(f'plan step {i}: requires_stopped_device; no action added')
            if action == 'sim_start':
                if mode != 'STOPPED':
                    raise ValueError(f'plan step {i}: already_running')
                mode = 'RUNNING'
            elif action == 'sim_stop':
                if mode != 'RUNNING':
                    raise ValueError(f'plan step {i}: already_stopped')
                mode = 'STOPPED'

    def validate_remedy_basis(self, steps):
        inspected = False
        for step in steps:
            if step['action'] == 'sim_inspect':
                inspected = True
            elif inspected and step['action'] in {'sim_maintenance', 'sim_set_parameter'}:
                raise ToolContractError('INSPECTION_RESULT_REQUIRED',
                    'Finish the inspection plan first. Use its actual receipt to propose a separate remedy; no steps were added.')
        if any(step['action'] == 'sim_maintenance' for step in steps):
            self.register_applied_receipts()
            state = self.rt.state()
            device = self.rt.sim.public_state(state['asset_id'])
            from industrial_agent.state.inspection_facts import latest_cleaning_basis
            operations = [dict(op) for op in self.rt.store.connection.execute('SELECT * FROM operations ORDER BY rowid')]
            if latest_cleaning_basis(state, operations, device['configuration_version']) is None:
                raise ToolContractError('CLEANING_BASIS_REQUIRED',
                    'Cleaning requires a current-task applied inspection confirming fouling or obstruction. No remedy was inferred.')

    def expert_tool(self, role, name, arguments, *, model_call=True, workorder_transition=None):
        self.check_stop()
        spec = next((t for t in self.tools(role) if t['function']['name'] == name), None)
        if spec is None:
            raise PermissionError('tool outside current expert role')
        if name not in {'submit_expert_result', 'read_evidence'}:
            Draft202012Validator(spec['function']['parameters']).validate(arguments)
        if model_call:
            self.rt.event('model_tool_proposal', role=role, call={'function': {'name': name, 'arguments': json.dumps(arguments)}})
        if name in {'read_report', 'read_record_segment', 'read_evidence_catalog'}:
            self.rt.meter.add(tool_calls=1)
            self.rt.event('tool_request', role=role, name=name, arguments=arguments)
            if name == 'read_report':
                value = self.report_value(arguments['report_ref'])
            elif name == 'read_evidence_catalog':
                value = self.read_evidence_catalog(**arguments)
            else:
                value = self.read_segment(**arguments)
            self.rt.event('tool_result', role=role, name=name, result=value)
            self.audit('domain_tool_result', role=role, name=name, result=value)
            return value
        if name == 'submit_expert_result':
            base = {**arguments, 'hypotheses': []}
            Draft202012Validator(spec['function']['parameters']).validate(base)
            result = ExpertResult.model_validate(base).model_dump()
            rejected = []; critical = False; accepted_facts = []
            if not isinstance(arguments.get('hypotheses', []), list):
                raise ValueError('hypotheses must be an array')
            for raw in arguments.get('hypotheses', []):
                try:
                    h = Hypothesis.model_validate(raw)
                    if h.status == 'verified_synthetic':
                        facts = [checked_inspection(self.rt.store, self.rt.state(), self.rt.state()['evidence'].get(eid, {})) for eid in h.support_ids]
                        fact = next((f for f in facts if f and f['verification_code'] == h.verification_code), None)
                        if fact is None:
                            if h.verification_code is None:
                                raise ValueError('verification_code is required for verified_synthetic; copy it from the cited applied inspection receipt')
                            raise ValueError('verified cause lacks matching real inspection support for verification_code')
                        self.audit('claim_interpretation', original=h.claim, canonical_fact=fact)
                        accepted_facts.append({'fact': fact, 'interpretation': h.claim,
                                               'machine_assertion': 'verification_code_and_receipt',
                                               'interpretation_is_not_verified_fact': True})
                        h.claim = fact['claim']
                    if set(h.support_ids + h.contradict_ids) - self.rt.state()['evidence'].keys():
                        raise ValueError('fabricated hypothesis evidence')
                    result['hypotheses'].append(h.model_dump())
                except ValueError as error:
                    critical |= isinstance(raw, dict) and (raw.get('status') == 'verified_synthetic' or bool(raw.get('support_ids')))
                    rejected.append({'claim': raw, 'error': compact_error(error)})
            if critical:
                self.accepted = None
                self.rt.store.system_accepted_hashes = set()
                self.put_meta('delegation_report_status', {'accepted': False, 'status': 'rejected',
                              'proposal_eligible': False, 'rejected_claims': rejected})
                self.audit('report_rejected', role=role, rejected_claims=rejected, same_delegation_correction=True)
                raise ToolContractError('REPORT_ASSERTION_REJECTED', 'Required factual assertions were rejected; correct this report within the remaining delegation budget.',
                                        rejected_claims=rejected)
            self.validate_report_background(result)
            try:
                require_reviewed_sources(result, self.rt.state()['evidence'], self.reviewed)
            except ValueError as error:
                cited = set(result['evidence_ids'])
                for hypothesis in result['hypotheses']:
                    cited.update(hypothesis['support_ids'] + hypothesis['contradict_ids'])
                missing = [self.source_reference(eid, origin='report_rejection') for eid in cited
                           if eid in self.rt.state()['evidence'] and self.rt.state()['evidence'][eid]['source_tool'] == 'search_fault_docs'
                           and (eid, self.rt.state()['evidence'][eid]['content_hash'], self.rt.state()['evidence'][eid]['source_version']) not in self.reviewed]
                raise ToolContractError('SOURCE_NOT_DELIVERED', str(error), read_references=missing) from error
            eligible = not critical
            self.rt.store.system_accepted_hashes = self.produced.copy() if eligible else set()
            merge_expert(self.rt.store, 'task', role, result, self.rt.state()['state_version'],
                         self.context_versions, produced_proposal_hashes=self.produced if eligible else ())
            self.accepted = result
            report_ref = self.save_accepted_report(role, result)
            handoffs = self.get_meta('latest_handoffs', {})
            handoffs[role] = self.proposal_handoff()
            self.put_meta('latest_handoffs', handoffs)
            self.put_meta('delegation_report_status', {'accepted': True, 'status': 'partial' if rejected else 'accepted',
                          'rejected_claims': rejected, 'accepted_facts': accepted_facts,
                          'produced_hashes': sorted(self.produced), 'proposal_eligible': eligible, 'report_ref': report_ref})
            self.audit('report_validation', role=role, result=result, validation=self.get_meta('delegation_report_status'))
            self.rt.event('expert_result_accepted', role=role, result=result)
            return {**self.get_meta('delegation_report_status'), 'result': result,
                    'handoff': handoffs[role], **self.draft_catalog()}
        if name in {'propose_workorder', 'propose_control_plan'}:
            if self.rt.spec['kind'] not in {'maintenance', 'workorder', 'draft'}:
                raise PermissionError('read-only task cannot produce a write plan')
            if self.produced:
                raise ValueError('one fixed proposal per delegation; return it before planning another')
        if name == 'propose_workorder' and workorder_transition is not None:
            workorder_transition = self.workorder_transition(workorder_transition['workorder_id'],
                                                            expected=workorder_transition)
            certificate = arguments['arguments'].get('certificate_id')
            if (arguments['action'] != workorder_transition['transition']
                    or arguments.get('target_id') != workorder_transition['workorder_id']
                    or (certificate is not None and certificate not in workorder_transition['certificate_ids'])):
                raise ToolContractError('WORKORDER_TRANSITION_CHANGED',
                    'Use the current action, target and applicable recovery certificate.',
                    current_transition=workorder_transition)
        if name == 'propose_control_plan':
            device = self.rt.sim.public_state(self.rt.state()['asset_id'])
            self.preflight_steps(device['operating_mode'], arguments['steps'])
            self.validate_remedy_basis(arguments['steps'])
        if name == 'read_evidence':
            result = self.read_source(arguments)
            self.rt.meter.add(tool_calls=1)
            self.rt.event('tool_request', role=role, name=name, arguments=arguments)
            self.rt.event('tool_result', role=role, name=name, result=result)
        elif name == 'list_workorders':
            from .upstream import native_workorder_list
            self.rt.meter.add(tool_calls=1)
            self.rt.event('tool_request', role=role, name=name, arguments=arguments)
            data = native_workorder_list(self)
            e = record_evidence(self.rt.store, 'task', name, self.rt.wo.db_name + ':' + self.rt.state()['asset_id'], digest(data), data)
            result = {'evidence_id': e['id'], **data}
            self.rt.event('tool_result', role=role, name=name, result=result)
        else:
            result = self.rt.execute_tool(role, name, arguments, workorder_transition=workorder_transition)
        if name == 'propose_control_plan':
            self.produced.add(result['plan']['hash'])
        elif name == 'propose_workorder':
            self.produced.add(result['proposal']['hash'])
        if name == 'search_fault_docs':
            result = copy.deepcopy(result)
            for item in result.get('evidence', []):
                e = self.rt.state()['evidence'][item['evidence_id']]
                item['source_content_hash'] = item.pop('content_hash')
                item['evidence_hash'] = e['content_hash']
                item['read_reference'] = self.source_reference(e['id'], origin='actual_search_result_metadata')
                item.update(self.prepare_delivery(item, 'original', evidence_id=e['id'],
                    evidence_hash=e['content_hash'], source_version=e['source_version']))
        if name == 'read_evidence':
            result = self.source_value(result)
        if name in {'propose_workorder', 'propose_control_plan'}:
            proposal = result.get('proposal', result.get('plan'))
            result = {**result, 'status': 'draft_prepared', 'business_effect_applied': False,
                      'next_actor': 'coordinator', 'next_step': 'submit_expert_result_then_return_for_exact_approval',
                      'proposal_ref': self.proposal_reference(proposal),
                      'message': '草案已准备，等待协调者提交精确审批；本次尚未创建工单或执行设备操作。'}
        if 'verified_workorder_handoff' in result:
            handoff = {'kind': 'draft_prepared', 'proposal_ref': result['proposal_ref'],
                       'verified_by': 'program', 'business_effect_applied': False,
                       'next_actor': 'coordinator', 'record': result.pop('verified_workorder_handoff')}
            result.update(handoff=handoff, next_step='return_for_exact_approval')
            self.put_meta('delegation_report_status', {'accepted': True, 'status': 'program_verified_handoff',
                          'produced_hashes': [result['proposal']['hash']], 'proposal_eligible': True})
            handoffs = self.get_meta('latest_handoffs', {})
            handoffs[role] = handoff
            self.put_meta('latest_handoffs', handoffs)
            self.audit('workorder_handoff_verified', handoff=handoff)
        self.audit('domain_tool_result', role=role, name=name, result=result)
        if name == 'sim_read_state':
            result = {**result, 'state': device_view(result['state'])}
            if 'observation_archive' in result['state']:
                result['state']['observation_archive']['evidence_id'] = result['evidence_id']
        return result

    def receipt_refs(self, proposal_hash):
        state = self.rt.state()
        proposal = state.get('proposal') or {}
        return [{'operation_id': op['operation_id'], 'status': op['status'], 'target_id': op['target_id'],
                 'receipt': json.loads(op['receipt_json']) if op['receipt_json'] else None,
                 'read': {'kind': 'operation', 'identity': op['operation_id']}}
                for op in self.rt.store.connection.execute('SELECT * FROM operations')
                if op['logical_step_key'].startswith(proposal_hash + ':') or
                (proposal.get('hash') == proposal_hash and op['logical_step_key'] == 'workorder:' + proposal['id'])]

    def progress_facts(self):
        """Monotonic relevant milestones; reads, wording and revision churn do not count."""
        snap = self.snapshot(); state = self.rt.state(); facts = set()
        for effect in snap['verified_effects']:
            facts.add('effect:' + effect['operation_id'])
        for workorder in snap['current_workorders']:
            facts.add('workorder:' + workorder['_id'] + ':' + workorder['status'])
        ready = {o['proposal_hash'] for o in snap['approval_options'] if o['status'] == 'ready_for_approval'}
        for proposal in snap['proposals']:
            if proposal['hash'] in ready:
                payload = copy.deepcopy(proposal['payload'])
                if isinstance(payload, dict):
                    payload = {k: v for k, v in payload.items() if k not in {'description'}}
                    if isinstance(payload.get('arguments'), dict):
                        payload['arguments'].pop('description', None)
                facts.add('valid_proposal:' + digest(payload))
        for evidence in state['evidence'].values():
            if evidence['source_tool'] == 'search_fault_docs' and evidence['content'].get('applicability_status') == 'CONFIRMED':
                facts.add('applicable_source:' + evidence['content_hash'])
        device = snap['current_device']; window = device['observations'][-RECOVERY_WINDOW_SAMPLES:]
        # Only distinct valid recovery samples are milestones, up to the public
        # window length per actual configuration, never arbitrary clock ticks.
        good = {o['timestamp'] for o in window if qualifying_recovery_sample(o)}
        for index in range(1, len(good) + 1):
            facts.add('recovery_samples:' + digest(device['parameters']) + ':' + str(index))
        if state['completion_certificates']:
            facts.add('recovery_certificate')
        return facts

    def start_progress(self):
        if self.get_meta('progress_seen') is None:
            self.put_meta('progress_seen', sorted(self.progress_facts()))

    def action_feedback(self, action, arguments, result, *, rejected=False):
        before = set(self.get_meta('progress_seen', [])); after = self.progress_facts()
        novel = after - before
        self.put_meta('progress_seen', sorted(before | after))
        snapshot = self.snapshot()
        pending = snapshot.get('pending_question') or {}
        awaiting_approval = (
            not rejected and snapshot['lifecycle'] == 'WAITING_USER'
            and pending.get('answered') is False
            and (action == 'pending_approval'
                 or (action == 'request_approval' and isinstance(result, dict)
                     and result.get('pending') == pending))
        )
        # Opening or resuming a durable approval is an intermediate step. Its
        # execution result still goes through the usual progress check.
        visits = 0 if novel else self.get_meta('no_progress_visits', 0) + int(not awaiting_approval)
        rejections = self.get_meta('consecutive_rejections', 0) + 1 if rejected else 0
        self.put_meta('no_progress_visits', visits); self.put_meta('consecutive_rejections', rejections)
        if rejected and self.last_blocker:
            self.last_blocker.update(action=action, arguments=arguments)
            self.put_meta('last_blocker', self.last_blocker)
        if (not rejected and self.last_blocker and
                (novel or self.last_blocker.get('action') == action or
                 isinstance(result, dict) and result.get('expert_result_accepted') is True)):
            self.audit('blocker_resolved', previous={**self.last_blocker, 'status': 'historical'}, by_action=action)
            self.last_blocker = None; self.put_meta('last_blocker', None)
        receipts = [{'operation_id': e['operation_id'], 'evidence_id': e['evidence_id']} for e in snapshot['verified_effects']]
        status = 'rejected' if rejected else result.get('status', 'accepted') if isinstance(result, dict) else 'accepted'
        identity = self.audit('action_feedback', action=action, arguments=arguments,
                              status=status, result=result, new_facts=sorted(novel), receipts=receipts)
        feedback = {'action': action, 'arguments': arguments, 'status': status,
                    'result_ref': {'kind': 'audit', 'identity': identity}, 'receipts': receipts,
                    'business_changes': sorted(novel), 'remaining_conditions': snapshot['public_goal_missing_conditions'],
                    'no_progress_visits': visits, 'consecutive_rejections': rejections}
        if isinstance(result, dict) and 'budget_feedback' in result:
            feedback['budget_feedback'] = result['budget_feedback']
        # Small results are kept whole; large results have an explicit raw audit
        # reference. No evidence is silently cut into an apparent complete text.
        if action == 'read_record' or len(json.dumps(result, ensure_ascii=False).encode()) <= self.rt.meter.config['generation'].get('feedback_inline_max_bytes', 8192):
            feedback['result'] = result
            if action == 'read_record':
                feedback['delivery'] = 'explicit_original_record_not_subject_to_navigation_summary_limit'
        else:
            feedback['result_in_archive'] = True
        recent = copy.deepcopy(feedback)
        if action == 'read_record':
            # The original is delivered once as last_result. Historical action
            # navigation must not duplicate it into every later request.
            recent.pop('result', None)
            recent['delivery'] = 'previous_explicit_read_original_retained_at_result_ref'
        self.put_meta('recent_actions', (self.get_meta('recent_actions', []) + [recent])[-4:])
        generation = self.rt.meter.config['generation']
        limit_reached = (visits >= generation['max_no_progress_visits']
                         or rejections >= generation['max_consecutive_action_rejections'])
        if limit_reached and not awaiting_approval:
            self.audit('quality_limit_reached', feedback=feedback)
            raise NoProgress('bounded actions without relevant progress: ' + json.dumps(feedback, ensure_ascii=False))
        return feedback

    def collect_recovery_window(self, max_ticks=3):
        """A delegated mechanical transaction, never diagnosis or a repair policy."""
        if type(max_ticks) is not int or not 1 <= max_ticks <= 3:
            raise ValueError('recovery collection permits one to three ticks')
        records = []
        for index in range(max_ticks + 1):
            self.check_stop()
            observed = self.expert_tool('monitoring', 'sim_read_state', {}, model_call=False)
            verified = self.expert_tool('monitoring', 'verify_feedback', {}, model_call=False)
            row = {'observation_evidence_id': observed['evidence_id'], 'verification': verified}
            records.append(row)
            self.audit('recovery_collection_sample', sample=row, model_tool_call=False,
                       source='delegated_recovery_collection')
            if verified['certificate_id'] or verified['effect'] == 'not_restored' or index == max_ticks:
                return {'status': 'certified' if verified['certificate_id'] else 'window_unqualified',
                        'samples': records, 'ticks_advanced': index,
                        'certificate_id': verified['certificate_id'], 'automatic_repair': False}
            context = self.wait_context()
            if not context['can_wait']:
                return {'status': 'window_unqualified', 'ticks_advanced': index, 'samples': records,
                        'certificate_id': None, 'automatic_repair': False,
                        'error_code': 'WAIT_CANNOT_SATISFY_CURRENT_CONDITIONS', 'wait_context': context}
            waited = self.wait_short(ticks=1)
            self.audit('recovery_collection_tick', result=waited, model_tool_call=False)

    def wait_context(self, device=None):
        state = self.rt.state()
        device = device or self.rt.sim.public_state(state['asset_id'])
        cached = [dict(o) for o in self.rt.store.connection.execute(
            "SELECT operation_id,status FROM operations WHERE task_id=? AND status IN ('pending','submitted')", ('task',))]
        scheduled = {e['operation_id'] for e in self.rt.sim.read(state['asset_id']).get('pending_events', [])}
        pending = [o for o in cached if o['operation_id'] in scheduled]
        verification_required = [o['operation_id'] for o in cached if o['operation_id'] not in scheduled]
        latest = (device.get('observations') or [{}])[-1]
        flow = latest.get('flow')
        sampling = (device['operating_mode'] == 'RUNNING' and qualifying_recovery_sample(latest)
                    and not verify_recovery(device))
        return {'can_wait': bool(pending) or sampling, 'max_ticks_per_action': 3,
                'pending_operations': pending, 'operating_mode': device['operating_mode'], 'latest_flow': flow,
                'latest_observation_valid': valid_running_feedback(latest),
                'can_collect_recovery_samples': sampling,
                'cached_operations_requiring_verification': verification_required,
                'purpose': 'pending_operation' if pending else 'distinct_time_feedback' if sampling else 'no_time_resolvable_condition',
                'message': '最多推进3 tick，每推进一 tick 检查实际反馈。' if pending or sampling else
                    '等待无法满足当前条件。没有待生效操作或需要继续采样的恢复窗口，请根据当前状态选择核验或处置。'}

    def wait_short(self, ticks=1):
        if type(ticks) is not int or not 1 <= ticks <= 3:
            raise ToolContractError('INVALID_WAIT_RANGE', 'Use one to three ticks, then inspect actual feedback.',
                                    received=ticks, allowed_range={'minimum': 1, 'maximum': 3})
        context = self.wait_context()
        if not context['can_wait']:
            raise ToolContractError('WAIT_CANNOT_SATISFY_CURRENT_CONDITIONS', context['message'], wait_context=context)
        pending = {o['operation_id'] for o in context['pending_operations']}
        for advanced in range(1, ticks + 1):
            result = self.control('wait_external', ticks=1)
            context = self.wait_context()
            still_pending = {o['operation_id'] for o in context['pending_operations']}
            if not context['can_wait'] or pending - still_pending:
                break
        return {**result, 'ticks_advanced': advanced, 'wait_context': context, 'operation_status_refreshed': False,
                'next_check': 'verify the same pending operation or read/verify the actual feedback; waiting is not recovery'}

    def control(self, action, *, expected_proposal_hash=None, expected_state_version=None,
                finish_source='coordinator', **arguments):
        self.check_stop()
        state = self.rt.state()
        if expected_state_version is not None and state['state_version'] != expected_state_version:
            if action == 'finish' and state['lifecycle'] == 'COMPLETED':
                return state
            raise Conflict('task state changed while verifying completion')
        if expected_proposal_hash is not None:
            key = 'approved_plan' if arguments['proposal_id'] == 'control_plan' else 'proposal'
            if (state.get(key) or {}).get('hash') != expected_proposal_hash:
                raise ToolContractError('NO_READY_PROPOSAL', 'The selected draft has been replaced. Read current ready_proposals.')
        value = Action(task_id='task', state_version=state['state_version'], action=action, **arguments)
        self.rt.event('coordinator_action', action=value.model_dump(exclude_none=True), protocol=VERSION)
        if action == 'finish':
            if value.lifecycle not in {None, 'COMPLETED'}:
                raise ValueError('use explicit waiting/handoff actions for non-completion')
            result = self.rt.finish_task(state, source=finish_source)
            completion = (result.get('outcome') or {}).get('maintenance_completion')
            if state['lifecycle'] != 'COMPLETED' and completion:
                self.audit('maintenance_finished', **completion)
        else:
            result = self.rt.dispatch(value, state['state_version'])
        self.rt.event('action_result', action=action, result=result)
        return result

    def request_approval(self, proposal_id):
        if self.rt.spec['kind'] in {'query', 'draft'}:
            raise PermissionError('this task authorizes no execution')
        snap = self.snapshot()
        # Direct domain callers can still use the runtime's current-plan alias.
        # The coordinator schema only advertises references to specific drafts.
        current_id = proposal_id
        if proposal_id == 'control_plan':
            current_id = next((p['proposal_id'] for p in snap['proposals'] if p['kind'] == 'control_plan'), proposal_id)
        historical = self.executed_proposal(current_id)
        if historical:
            return {**historical, 'proposal_hash': historical['proposal_ref']['proposal_hash'],
                    'new_effect': False, 'current_workorders': snap['current_workorders'],
                    'message': '该草案已执行。请依据当前工单状态和执行回执决定下一项。'}
        draft = next((p for p in snap['ready_proposals'] if p['proposal_id'] == current_id), None)
        if draft is None:
            raise ToolContractError('NO_READY_PROPOSAL', 'proposal is not a current ready unexecuted object',
                received=proposal_id, ready_proposal_refs=[p['proposal_ref'] for p in snap['ready_proposals']],
                executed_proposal_history=snap['executed_proposal_history'],
                workorder_transitions=snap['workorder_transitions'],
                guidance='文字流程或专家建议不是可审批草案；没有真实proposal_ref时先委派计划专家。')
        runtime_id = 'control_plan' if draft['kind'] == 'control_plan' else current_id
        if draft['kind'] == 'workorder':
            require_current_draft(snap, self.rt.state()['proposal'])
        self.control('request_approval', proposal_id=runtime_id, expected_proposal_hash=draft['hash'])
        return {'status': 'approval_requested', 'proposal_id': proposal_id,
                'proposal_ref': draft['proposal_ref'],
                'pending': self.rt.state()['pending_question']}

    def executed_proposal(self, proposal_id):
        return next((p for p in self.get_meta('executed_proposal_history', {}).values()
                     if p['proposal_ref']['proposal_id'] == proposal_id), None)

    def grant(self, pending):
        state = self.rt.state()
        if state['lifecycle'] == 'WAITING_USER':
            if state['pending_question']['proposal_hash'] != pending['proposal_hash']:
                raise Conflict('pending approval was replaced')
            if pending['kind'] == 'workorder_approval':
                proposal = state.get('proposal') or {}
                if proposal.get('hash') != pending['proposal_hash']:
                    raise Conflict('pending workorder draft was replaced')
                require_current_draft(self.snapshot(), proposal)
            validate_pending(self.rt)
            if pending['kind'] == 'control_approval':
                plan = state['approved_plan']
                self.preflight_steps(self.rt.sim.public_state(state['asset_id'])['operating_mode'], plan['steps'])
                self.validate_remedy_basis(plan['steps'])
            self.rt.approve_pending()
        state = self.rt.state()
        grant = state.get('plan_approval' if pending['kind'] == 'control_approval' else 'approval') or {}
        if grant.get('revoked') or grant.get('plan_hash', grant.get('proposal_hash')) != pending['proposal_hash']:
            raise PermissionError('no exact grant for execution')
        self.rt.event('synthetic_user_approval', proposal_hash=pending['proposal_hash'], synthetic=True)
        return pending

    def retire_stale_workorder_approval(self, pending, error):
        state = self.rt.state()
        question = state.get('pending_question') or {}
        if question.get('proposal_hash') != pending['proposal_hash']:
            raise Conflict('pending workorder approval changed before retirement')
        grant = state.get('approval')
        if grant and grant.get('proposal_hash') == pending['proposal_hash']:
            grant = {**grant, 'revoked': True}
        feedback = self.blocker(error)
        self.rt.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
            event_kind='workorder_approval_stale', lifecycle='RUNNING', pending_question=None, approval=grant)
        self.audit('workorder_approval_stale', proposal_hash=pending['proposal_hash'], feedback=feedback)
        return feedback

    def execute(self, pending):
        self.check_stop()
        # Revalidate current basis before an unexecuted device plan reaches the gateway.
        plan = self.rt.state().get('approved_plan')
        if pending['kind'] == 'control_approval' and not self.receipt_refs(pending['proposal_hash']):
            self.validate_remedy_basis(plan['steps'])
        if pending['kind'] == 'workorder_approval' and not self.receipt_refs(pending['proposal_hash']):
            proposal = self.rt.state().get('proposal') or {}
            if proposal.get('hash') != pending['proposal_hash']:
                raise Conflict('approved workorder draft was replaced')
            require_current_draft(self.snapshot(), proposal)
        # Existing gateway operation IDs make node re-entry effect-idempotent.
        try:
            self.rt.execute_exact_approved(pending['kind'], pending['proposal_hash'])
            self.check_stop()
            self.register_applied_receipts()
            self.snapshot()  # Persist executed draft identity/receipts before any later draft replaces it.
            return getattr(self.rt, 'last_automatic_execution_result', {})
        except Exception as error:
            if isinstance(error, (Conflict, UsageUnverified)) or self.rt.state()['budget']['unknown_usage_calls']:
                raise
            relevant = [dict(op) for op in self.rt.store.connection.execute('SELECT * FROM operations')
                        if op['logical_step_key'].startswith(pending['proposal_hash'] + ':')]
            state = self.rt.state()
            proposal = state.get('proposal') or {}
            if pending['kind'] == 'workorder_approval' and proposal.get('hash') == pending['proposal_hash']:
                relevant += [dict(op) for op in self.rt.store.connection.execute('SELECT * FROM operations')
                             if op['logical_step_key'] == 'workorder:' + proposal['id']]
            failed = [op for op in relevant if op['status'] == 'failed']
            trusted = bool(failed) and all(op['status'] in {'succeeded', 'failed'} for op in relevant)
            for op in failed:
                receipt = json.loads(op['receipt_json'] or '{}')
                trusted &= (receipt.get('execution_status') == 'rejected' and
                            receipt.get('operation_id') == op['operation_id'] and
                            receipt.get('asset_id') == state['asset_id'] and
                            receipt.get('payload_hash') == op['payload_hash'])
            count = self.get_meta('known_no_effect_returns', 0)
            cap = self.rt.meter.config['generation']['known_no_effect_returns']
            if not trusted or count >= cap:
                raise
            self.put_meta('known_no_effect_returns', count + 1)
            grant_name = 'plan_approval' if pending['kind'] == 'control_approval' else 'approval'
            grant = copy.deepcopy(state.get(grant_name))
            if grant:
                grant['revoked'] = True
            self.rt.store.update_task('task', state['state_version'], event_id=uuid.uuid4().hex,
                event_kind='known_no_effect_return', lifecycle='RUNNING', outcome=None, **{grant_name: grant})
            return {'known_business_rejection': True, 'no_effect_for_rejected_operations': True,
                    'previous_successful_steps_retained': True, 'approval_revoked': True,
                    'automatic_retry': False, 'feedback': self.blocker(error)}

    def read_record(self, kind, identity='', cursor=0, limit=20):
        if not 1 <= limit <= 50 or cursor < 0:
            raise ValueError('invalid history page')
        state = self.rt.state()
        if kind == 'audit':
            entries = []
            total = cursor
            if self.audit_path.exists():
                for index, line in enumerate(self.audit_path.open(), 1):
                    row = json.loads(line)
                    if identity and row['id'] == identity:
                        return row
                    if not identity and index > cursor:
                        entries.append({'event_cursor': index, **row}); total = index
                        if len(entries) >= limit:break
            if identity:raise ValueError('unknown audit ID')
            return {'entries': entries, 'next_cursor': total}
        if kind == 'evidence_catalog':
            catalog = self.read_evidence_catalog(cursor, limit, legacy_keys=True)
            return {'entries': catalog['entries'], **catalog['page']}
        if kind == 'evidence':
            if identity not in state['evidence']:
                raise ValueError('unknown evidence ID')
            return copy.deepcopy(state['evidence'][identity])
        if kind == 'report':
            accepted = self.get_meta('accepted_reports', {}).get(identity)
            if accepted is not None:
                return {'report_ref': identity, **copy.deepcopy(accepted)}
            if identity not in state['expert_results']:
                raise ValueError('unknown report role')
            return copy.deepcopy(state['expert_results'][identity])
        if kind == 'operation':
            op = self.rt.store.operation(identity)
            if not op or op['task_id'] != 'task':
                raise ValueError('unknown task operation')
            return dict(op)
        if kind == 'proposal':
            p = next((p for p in (state.get('proposal'), state.get('approved_plan')) if p and p['hash'] == identity), None)
            if p is None:
                raise ValueError('unknown current proposal hash; inspect history for older objects')
            return copy.deepcopy(p)
        if kind != 'history':
            raise ValueError('unknown record kind')
        rows = self.rt.store.connection.execute('SELECT rowid AS event_cursor,* FROM task_events WHERE rowid>? ORDER BY rowid LIMIT ?', (cursor, limit + 1)).fetchall()
        entries = [dict(row) for row in rows[:limit]]
        return {'entries': entries, 'has_more': len(rows) > limit,
                'next_cursor': entries[-1]['event_cursor'] if entries else cursor}

    def read_evidence_catalog(self, cursor=0, limit=16, *, legacy_keys=False):
        latest = self.current_source_records()
        entries = []
        for record in latest[cursor:cursor + limit]:
            identity = {'evidence_id': record['id'], 'evidence_hash': record['content_hash'],
                        'source_version': record['source_version']}
            content = record['content']
            item = {**identity, 'source_tool': record['source_tool'], 'source_id': record['source_id'],
                    'source_content_hash': content.get('content_hash') if isinstance(content, dict) else None,
                    'read_reference': self.source_reference(record['id'], origin='catalog_metadata')}
            if legacy_keys:
                item.update(id=record['id'], content_hash=record['content_hash'])
            entries.append(self.prepare_delivery(item, 'catalog', **identity))
        next_cursor = cursor + len(entries)
        return {'entries': entries, 'page': {'total': len(latest), 'next_cursor': next_cursor,
                                             'has_more': next_cursor < len(latest)}}

    def blocker(self, error):
        self.last_blocker = {'kind': type(error).__name__, 'message': compact_error(error), 'status': 'current'}
        if isinstance(error, ToolContractError):
            self.last_blocker.update(error_code=error.code, details=error.details)
        self.put_meta('last_blocker', self.last_blocker)
        self.audit('known_rejection', blocker=self.last_blocker)
        return self.last_blocker

    def close(self):
        self.meta.close()
        self.rt.close()
