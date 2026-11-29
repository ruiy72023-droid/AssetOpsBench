"""Persist reservations and incurred usage separately from preflight rejection."""
import json
import time
import uuid

from .config import load_budget


class BudgetExhausted(RuntimeError):
    def __init__(self, message, *, exceeded=None):
        super().__init__(message)
        self.exceeded = exceeded or {}


class BudgetReservationRejected(BudgetExhausted):
    def __init__(self, error, reservation, input_size, output_limit, *, input_tokens=None):
        super().__init__(str(error), exceeded=error.exceeded)
        limits = {
            key: {'limit': value['limit'], 'attempted_total': value['attempted_total']}
            for key, value in self.exceeded.items()
        }
        if 'tokens' in limits:
            tokens = limits['tokens']
            tokens['remaining'] = tokens['limit'] - (tokens['attempted_total'] - reservation)
        self.feedback = {'error_code': 'TASK_BUDGET_RESERVATION_REJECTED', 'request_sent': False,
                         'required_reservation_tokens': reservation, 'input_bytes': input_size,
                         'reserved_output_tokens': output_limit, 'limits': limits}
        if input_tokens is not None:
            self.feedback['input_tokens'] = input_tokens


class Meter:
    def __init__(self,store,task_id):
        self.store,self.task_id=store,task_id;self.config,self.source=load_budget();self.started=time.monotonic()
        self.start_wall=store.load_task(task_id)['budget']['active_wall_seconds']
        self.remote_envelope_checked=False
        self.envelope_control=None
        self.task_scope=str(store.path.resolve())+'#'+task_id+'#'+str(store.load_task(task_id)['goal_version'])

    def release_envelope(self):
        if self.remote_envelope_checked:
            from .spending import release_task_envelope
            release_task_envelope(self.envelope_control,self.task_scope)
            self.remote_envelope_checked=False

    def add(self, *, incurred=False, **counts):
        state=self.store.load_task(self.task_id);b=state['budget']
        b['active_wall_seconds']=self.start_wall+time.monotonic()-self.started
        for k,v in counts.items():b[k]+=v
        limits=self.config['limits'];mapping={'coordinator_steps':'coordinator_steps','tool_calls':'tool_calls','api_calls':'api_calls','tokens':'input_plus_output_tokens','active_wall_seconds':'active_wall_seconds'}
        exceeded={k:{'attempted_total':b[k],'limit':limits[v]} for k,v in mapping.items() if b[k]>limits[v]}
        if exceeded and not incurred:raise BudgetExhausted('shared task budget exhausted: '+json.dumps(exceeded,sort_keys=True), exceeded=exceeded)
        self.store.update_task(self.task_id,state['state_version'],event_id=uuid.uuid4().hex,event_kind='budget_accounting',budget=b)
        if exceeded:raise BudgetExhausted('incurred usage exceeded shared task budget: '+json.dumps(exceeded,sort_keys=True))

    def chat(self,provider,messages,*,_prepared_local=None,**options):
        # Remote requests reserve conservatively by bytes. Local inference can
        # reserve the real template tokens. Reported usage settles either path.
        from .api_sizing import input_bytes
        from .api_config import API
        purpose=options.pop('_purpose',None)
        maximum=options.get('max_tokens',provider.max_tokens)
        backend = getattr(provider, 'backend', 'api')
        counts_api = int(backend == 'api')
        counts_unknown = int(backend in {'api', 'local'})
        effective={'max_tokens':maximum,**options}
        if getattr(provider,'backend',None)=='api':
            if not self.remote_envelope_checked:
                from .spending import require_task_envelope
                self.envelope_control=require_task_envelope(self.config,task_scope=self.task_scope)
                self.remote_envelope_checked=True
            effective={'model':provider.model,'stream':False,'temperature':0,**API['generation'],**effective}
        prepared = _prepared_local
        if prepared is None and backend == 'local' and hasattr(provider, 'prepare_request'):
            prepared = provider.prepare_request(provider.request_body(messages, **effective))
        input_tokens = None
        if prepared is not None:
            effective = prepared.body
            maximum = effective['max_tokens']
            input_tokens = prepared.prompt_tokens
        input_size = input_bytes(messages, effective)
        reserve = (input_size if input_tokens is None else input_tokens) + maximum
        try:
            self.add(api_calls=counts_api, tokens=reserve)
        except BudgetExhausted as error:
            raise BudgetReservationRejected(error, reserve, input_size, maximum, input_tokens=input_tokens) from error
        try:
            if getattr(provider,'backend',None)=='api':
                if purpose:options['_purpose']=purpose
                options['_task_scope']=self.task_scope
            message,usage=provider.send_request(prepared) if prepared is not None else provider.chat(messages,**options)
        except Exception:
            reported=getattr(provider,'last_usage',None)
            if getattr(provider,'last_request_sent',None) is False:
                self.add(incurred=True,api_calls=-counts_api,tokens=-reserve)
            elif reported:self.add(incurred=True,tokens=reported['total_tokens']-reserve)
            else:self.add(incurred=True,unknown_usage_calls=counts_unknown)
            raise
        if usage:self.add(incurred=True,tokens=usage['total_tokens']-reserve)
        else:self.add(incurred=True,unknown_usage_calls=counts_unknown)
        return message
