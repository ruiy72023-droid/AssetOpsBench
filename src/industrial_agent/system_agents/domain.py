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


class UserStop(RuntimeError):
    pass


class DomainEngine(SemanticRuntime):
    """Reuse domain operations, never the historical coordinator/expert runner."""
    def run(self):
        raise RuntimeError('Use SystemAgents graph; legacy run is disabled')

    def expert(self, *args, **kwargs):
        raise RuntimeError('Use standard LangChain expert; legacy expert loop is disabled')

    def approve_pending(self, message='批准当前精确方案', *, cancel=False):
        # Grant and execution are separate durable graph nodes.
        return Runtime.approve_pending(self, message, cancel=cancel)


class DomainSession:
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
        self.meta.commit()
        self.reviewed = set()
        self.produced = set()
        self.accepted = None
        self.context_versions = {}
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
                raise UserStop('user stop marker: ' + str(path))
        if self.rt.state()['budget']['unknown_usage_calls']:
            raise UsageUnverified('unreconciled task usage blocks new calls')

    def bootstrap(self, public):
        self.rt.bootstrap_task(public['goal'], public['kind'], public['permissions'], structured_intent={
            'asset_id': public['asset_id'], 'goal': public['goal'], 'kind': public['kind'],
            'constraints': ['synthetic_only']})
        self.audit('task_initialized', public=public)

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
        state = self.rt.state()
        response = self.rt.wo.client.post('_find', json={'selector': {'assetnum': state['asset_id']}})
        response.raise_for_status()
        workorders = [{k: w[k] for k in ('_id', '_rev', 'status', 'assetnum') if k in w}
                      for w in response.json()['docs']]
        actions = []
        for op in self.rt.store.connection.execute('SELECT * FROM operations ORDER BY rowid'):
            if op['status'] == 'succeeded':
                receipt = json.loads(op['receipt_json'] or '{}')
                actions.append({'operation_id': op['operation_id'], 'action': receipt.get('action'),
                                'target_id': op['target_id'], 'inspection_result': receipt.get('inspection_result'),
                                'execution_status': receipt.get('execution_status')})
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
            proposals.append({'kind': kind, 'proposal_id': 'control_plan' if kind == 'control_plan' else obj['id'],
                'hash': obj['hash'], 'payload': obj.get('payload', obj.get('steps')), 'executed': executed,
                'grant': grant, 'detail_ref': {'kind': 'proposal', 'id': obj['hash']}})
        certificates = state.get('completion_certificates', {})
        target = __import__('re').search(r'temperature_setpoint\s*=\s*([\d.]+)', state['goal'])
        missing = []
        if target and device['parameters']['temperature_setpoint'] != float(target.group(1)):
            missing.append({'condition': 'public_temperature_target', 'actual': device['parameters']['temperature_setpoint'], 'target': float(target.group(1))})
        if not certificates:
            missing.append({'condition': 'valid_recovery_certificate', 'present': False})
        if not any(w['status'] == 'COMP' for w in workorders):
            missing.append({'condition': 'completed_workorder', 'present': False})
        registry = []
        for eid, e in state['evidence'].items():
            registry.append({'evidence_id': eid, 'source_tool': e['source_tool'], 'source_version': e['source_version'],
                             'content_hash': e['content_hash']})
        reports = {role: {'summary': result['summary'], 'evidence_ids': result['evidence_ids'],
                         'gaps': result.get('gaps', []), 'report_ref': role,
                         'status': next((n['status'] for n in state['plan_nodes'] if n['id'] == 'expert:' + role), 'unknown')}
                   for role, result in state['expert_results'].items()}
        return {'public_goal': state['goal'], 'goal_kind': self.rt.spec['kind'], 'permissions': state['permissions'],
                'current_device': {k: device[k] for k in ('asset_id', '_rev', 'operating_mode', 'parameters', 'alarms', 'equipment', 'observations', 'simulation_time')},
                'current_workorders': workorders, 'verified_effects': actions, 'proposals': proposals,
                'approval_options': [o for o in approval_options(state) if not any(p['proposal_id'] == o['proposal_id'] and p['executed'] for p in proposals)],
                'reports': reports, 'certificates': certificates, 'public_goal_missing_conditions': missing,
                'evidence_registry': registry, 'last_blocker': self.last_blocker,
                'pending_question': state.get('pending_question'), 'lifecycle': state['lifecycle'],
                'simulation_contract': self.rt.public_state()['project_simulation_contract'],
                'application_current_state_provided': True}

    def begin_expert(self, role):
        device = self.observe_context()
        self.reviewed, self.produced, self.accepted = set(), set(), None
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
        return [s for s in self.rt.expert_tools(role)
                if s['function']['name'] not in {'execute_workorder', 'execute_control_plan'}]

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

    def expert_tool(self, role, name, arguments):
        self.check_stop()
        spec = next((t for t in self.tools(role) if t['function']['name'] == name), None)
        if spec is None:
            raise PermissionError('tool outside current expert role')
        Draft202012Validator(spec['function']['parameters']).validate(arguments)
        self.rt.event('model_tool_proposal', role=role, call={'function': {'name': name, 'arguments': json.dumps(arguments)}})
        if name == 'submit_expert_result':
            result = ExpertResult.model_validate(arguments).model_dump()
            require_reviewed_sources(result, self.rt.state()['evidence'], self.reviewed)
            self.rt.store.system_accepted_hashes = self.produced.copy()
            merge_expert(self.rt.store, 'task', role, result, self.rt.state()['state_version'],
                         self.context_versions, produced_proposal_hashes=self.produced)
            self.accepted = result
            self.rt.event('expert_result_accepted', role=role, result=result)
            return {'accepted': True, 'result': result, 'proposals_produced': sorted(self.produced)}
        if name in {'propose_workorder', 'propose_control_plan'}:
            if self.rt.spec['kind'] not in {'maintenance', 'workorder', 'draft'}:
                raise PermissionError('read-only task cannot produce a write plan')
            if self.produced:
                raise ValueError('one fixed proposal per delegation; return it before planning another')
        if name == 'propose_control_plan':
            device = self.rt.sim.public_state(self.rt.state()['asset_id'])
            self.preflight_steps(device['operating_mode'], arguments['steps'])
        result = self.rt.execute_tool(role, name, arguments)
        if name == 'read_evidence':
            self.reviewed.add((result['id'], result['content_hash'], result['source_version']))
        elif name == 'search_fault_docs':
            # Return complete actual sources; do not make the model resolve pool references.
            for item in result.get('evidence', []):
                source = self.rt.state()['evidence'][item['evidence_id']]
                self.reviewed.add((source['id'], source['content_hash'], source['source_version']))
        elif name == 'propose_control_plan':
            self.produced.add(result['plan']['hash'])
        elif name == 'propose_workorder':
            self.produced.add(result['proposal']['hash'])
        self.audit('domain_tool_result', role=role, name=name, result=result)
        return result

    def control(self, action, **arguments):
        state = self.rt.state()
        value = Action(task_id='task', state_version=state['state_version'], action=action, **arguments)
        self.rt.event('coordinator_action', action=value.model_dump(exclude_none=True), protocol=VERSION)
        result = self.rt.dispatch(value, state['state_version'])
        self.rt.event('action_result', action=action, result=result)
        return result

    def request_approval(self, proposal_id):
        if self.rt.spec['kind'] in {'query', 'draft'}:
            raise PermissionError('this task authorizes no execution')
        snap = self.snapshot()
        option = next((o for o in snap['approval_options'] if o['proposal_id'] == proposal_id and o['status'] == 'ready_for_approval'), None)
        if option is None:
            raise ValueError('proposal is not a current ready unexecuted object')
        return self.control('request_approval', proposal_id=proposal_id)

    def grant(self, pending):
        state = self.rt.state()
        if state['lifecycle'] == 'WAITING_USER':
            if state['pending_question']['proposal_hash'] != pending['proposal_hash']:
                raise Conflict('pending approval was replaced')
            validate_pending(self.rt)
            if pending['kind'] == 'control_approval':
                plan = state['approved_plan']
                self.preflight_steps(self.rt.sim.public_state(state['asset_id'])['operating_mode'], plan['steps'])
            self.rt.approve_pending()
        state = self.rt.state()
        grant = state.get('plan_approval' if pending['kind'] == 'control_approval' else 'approval') or {}
        if grant.get('revoked') or grant.get('plan_hash', grant.get('proposal_hash')) != pending['proposal_hash']:
            raise PermissionError('no exact grant for execution')
        self.rt.event('synthetic_user_approval', proposal_hash=pending['proposal_hash'], synthetic=True)
        return pending

    def execute(self, pending):
        self.check_stop()
        # Existing gateway operation IDs make node re-entry effect-idempotent.
        try:
            self.rt.execute_exact_approved(pending['kind'], pending['proposal_hash'])
            return getattr(self.rt, 'last_automatic_execution_result', {})
        except Exception as error:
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
        if kind == 'evidence':
            if identity not in state['evidence']:
                raise ValueError('unknown evidence ID')
            return copy.deepcopy(state['evidence'][identity])
        if kind == 'report':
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

    def blocker(self, error):
        self.last_blocker = {'kind': type(error).__name__, 'message': str(error)}
        self.put_meta('last_blocker', self.last_blocker)
        self.audit('known_rejection', blocker=self.last_blocker)
        return self.last_blocker

    def close(self):
        self.meta.close()
        self.rt.close()
