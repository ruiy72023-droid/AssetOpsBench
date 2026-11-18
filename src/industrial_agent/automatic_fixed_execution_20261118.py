"""Deterministic execution of exactly approved payloads; no model route choice."""
VERSION='automatic_exact_approved_payload_v1_20261118'

class AutomaticFixedExecution:
    def automatic_execution_enabled(self):
        return self.meter.config['generation'].get('automatic_execution_policy')==VERSION

    def approve_pending(self,message='批准当前方案',*,cancel=False):
        pending=dict(self.state().get('pending_question') or {})
        result=super().approve_pending(message,cancel=cancel)
        if self.automatic_execution_enabled() and not cancel and pending.get('kind') in {'control_approval','workorder_approval'}:
            state=self.state();grant=state.get('plan_approval' if pending['kind']=='control_approval' else 'approval') or {}
            self.event('synthetic_user_approval',proposal_hash=pending['proposal_hash'],synthetic=True,
                       approval_id=grant.get('id'),validation_completed=True,automatic_execution_follows=True)
            self.execute_exact_approved(pending['kind'],pending['proposal_hash'])
        return result

    def execute_exact_approved(self,kind,expected_hash):
        state=self.state()
        plan=state.get('approved_plan') or {};p=state.get('proposal') or {}
        if kind=='control_approval':
            if plan.get('hash')!=expected_hash:raise ValueError('automatic execution cannot substitute a different control plan')
            grant=state.get('plan_approval') or {}
            if grant.get('revoked') or grant.get('plan_hash')!=expected_hash or grant.get('goal_version')!=state['goal_version']:
                raise PermissionError('automatic execution has no exact active plan approval')
            name='execute_control_plan';args={'plan_hash':expected_hash}
        else:
            if p.get('hash')!=expected_hash:raise ValueError('automatic execution cannot substitute a different workorder proposal')
            grant=state.get('approval') or {}
            if grant.get('revoked') or grant.get('proposal_hash')!=expected_hash or grant.get('goal_version')!=state['goal_version']:
                raise PermissionError('automatic execution has no exact active workorder approval')
            name='execute_workorder';args={'proposal_id':p['id']}
        self.event('automatic_fixed_execution_started',kind_of_approval=kind,approved_hash=expected_hash,
                   executor_policy=VERSION,model_selected_execution=False)
        # Existing gateway validates exact hashes, current permissions/revisions,
        # preconditions, operation identity and real receipts on every write.
        try:
            result=self.execute_tool('workorder',name,args)
        except Exception as error:
            self.block_automatic_execution(expected_hash,error)
            raise
        self.last_automatic_execution_result=result
        status=result.get('execution',result.get('status'))
        self.event('automatic_fixed_execution_result',approved_hash=expected_hash,result=result,
                   no_recovery_claim=True,executor_policy=VERSION)
        if status not in {'applied','succeeded','pending','submitted','accepted'}:
            error=RuntimeError('automatic approved execution stopped without retry: '+str(status))
            self.block_automatic_execution(expected_hash,error)
            raise error
        return result

    def block_automatic_execution(self,expected_hash,error):
        import uuid
        state=self.state()
        outcome={'source':'automatic_exact_executor','error_kind':type(error).__name__,
                 'error':str(error)[:500],'approved_hash':expected_hash,'automatic_retry':False}
        self.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,
            event_kind='automatic_execution_blocked',lifecycle='FAILED_BLOCKED',outcome=outcome)
        self.event('automatic_execution_blocked',**outcome)

    def dispatch(self,action,version):
        if self.automatic_execution_enabled() and action.action=='delegate_workorder' and action.workorder_intent!='read_or_propose':
            raise ValueError('This protocol executes exact approved payloads automatically. Coordinator workorder delegations only draft; no extra execution was submitted.')
        result=super().dispatch(action,version)
        if self.automatic_execution_enabled() and action.action=='verify_operation' and result.get('status')=='succeeded':
            s=self.state();p=s.get('approved_plan') or {};progress=s.get('plan_progress') or {};g=s.get('plan_approval') or {}
            if p and progress and g.get('plan_hash')==p['hash'] and not g.get('revoked') and progress['index']<len(p['steps']):
                # Resume only after explicit real verification of the active
                # fixed plan's prior step, never after an unrelated operation.
                op=self.store.operation(action.operation_id)
                if op and op['logical_step_key'].startswith(p['hash']+':'):
                    self.execute_exact_approved('control_approval',p['hash'])
        return result
