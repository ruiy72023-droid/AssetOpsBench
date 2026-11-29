"""Standard LangChain model adapter through the existing metered backends."""
from __future__ import annotations
import copy
import json
from typing import Any
from pydantic import ConfigDict, Field
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from industrial_agent.budget import BudgetExhausted, BudgetReservationRejected
from industrial_agent.provider import UsageUnverified
from .context import check_request, fit_explicit_records


class ModelOutputError(ValueError):
    """Known completed model output is unusable; no tool was dispatched."""


class DecisionBudgetExhausted(BudgetExhausted):
    """One coordinator invocation used its initial call and correction allowance."""


def wire_messages(messages):
    result = []
    for message in messages:
        role = {'human': 'user', 'ai': 'assistant', 'system': 'system', 'tool': 'tool'}[message.type]
        row = {'role': role, 'content': message.content}
        if isinstance(message, AIMessage):
            calls = message.tool_calls
            if calls:
                row['tool_calls'] = [{'id': c['id'], 'type': 'function', 'function': {
                    'name': c['name'], 'arguments': json.dumps(c['args'], ensure_ascii=False)}} for c in calls]
            if message.additional_kwargs.get('reasoning_content'):
                row['reasoning_content'] = message.additional_kwargs['reasoning_content']
        if isinstance(message, ToolMessage):
            row['tool_call_id'] = message.tool_call_id
        result.append(row)
    return result


class MeteredChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    backend: Any = Field(exclude=True)
    domain: Any = Field(exclude=True)
    role: str
    call_limit: int
    max_tokens: int
    bound_tools: list = Field(default_factory=list)
    counters: dict = Field(default_factory=lambda: {'calls': 0}, exclude=True)
    cache: Any = False

    @property
    def _llm_type(self):
        return 'assetops-metered-chat'

    @property
    def _identifying_params(self):
        return {'model': self.backend.model, 'role': self.role}

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        if tool_choice not in (None, 'auto'):
            raise ValueError('Only native automatic tool selection is supported')
        return self.model_copy(update={'bound_tools': [convert_to_openai_tool(t) for t in tools]})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if stop:
            raise ValueError('Stop-string truncation is not part of this protocol')
        if self.counters['calls'] >= self.call_limit:
            error = DecisionBudgetExhausted if self.role == 'coordinator' else BudgetExhausted
            raise error('bounded ' + self.role + ' model turns exhausted')
        self.domain.check_stop()
        wire = wire_messages(messages)
        options = {'tools': self.bound_tools, 'tool_choice': 'auto', 'max_tokens': self.max_tokens}
        if hasattr(self.backend, 'request_body'):
            body = self.backend.request_body(wire, **options)
        else:
            body = {'model': self.backend.model, **options}
        try:
            wire, prepared = fit_explicit_records(self.domain, self.backend, wire, body,
                compact_coordinator=self.role == 'coordinator')
            size = check_request(wire, body, self.domain.rt.meter.config['generation']['api_max_input_bytes'])
        except BudgetExhausted as error:
            self.domain.audit('context_boundary_closed', role=self.role, messages=wire,
                              tools=self.bound_tools, reason=str(error), request_sent=False,
                              reasoning_preserved=True, automatic_redelegation=False)
            raise
        self.domain.audit('request_context_checked', role=self.role, input_bytes=size,
                          byte_limit=self.domain.rt.meter.config['generation']['api_max_input_bytes'],
                          reasoning_preserved=True, tools_paired=True,
                          input_tokens=prepared.prompt_tokens if prepared is not None else None)
        self.counters['calls'] += 1
        if self.role == 'coordinator':
            self.domain.rt.meter.add(coordinator_steps=1)
        else:
            self.domain.rt.meter.add(expert_steps=1)
        request = {'role': self.role, 'messages': wire, 'tools': self.bound_tools,
                   'max_tokens': self.max_tokens, 'model': self.backend.model,
                   'generation_options': copy.deepcopy(getattr(self.backend, 'generation_options', {})),
                   'delegation_turn': self.counters['calls']}
        request['delegation_id'] = self.domain.get_meta('active_delegation') if self.role != 'coordinator' else None
        call_id = self.domain.audit('model_request', request=request)
        try:
            response = self.domain.rt.meter.chat(self.backend, wire,
                tools=self.bound_tools, tool_choice='auto', max_tokens=self.max_tokens,
                _prepared_local=prepared, _purpose=getattr(self.backend, 'purpose',
                    'teacher_coordinator' if self.backend.model == 'glm-5.3' else
                    'coordinator' if self.role == 'coordinator' else 'expert'))
        except BaseException as error:
            if isinstance(error, BudgetReservationRejected) and prepared is not None:
                initial_user = next((m['content'] for m in wire if m['role'] == 'user'), '')
                error.effective_user_bytes = len(initial_user.encode('utf-8'))
            if isinstance(error, BudgetReservationRejected):
                failure = error.feedback
            else:
                sent = getattr(self.backend, 'last_request_sent', None)
                failure = {'request_sent': sent, 'usage': self.backend.last_usage if sent else None}
            self.domain.audit('model_failure', call_id=call_id,
                              error_kind=type(error).__name__, error=str(error), **failure)
            raise
        usage = getattr(self.backend, 'last_usage', None)
        if usage is None and getattr(self.backend, 'backend', '') != 'scripted':
            raise UsageUnverified('model returned no reconciled usage')
        self.domain.audit('model_response', call_id=call_id, response=response, usage=usage,
                          raw_response=getattr(self.backend, 'last_raw_response', None))
        self.domain.record_model_delivery(self.role, call_id, wire)
        calls = []
        for raw in response.get('tool_calls') or []:
            try:
                args = json.loads(raw['function']['arguments'])
            except (ValueError, TypeError) as error:
                raise ModelOutputError('native tool arguments are not complete JSON') from error
            if not isinstance(args, dict):
                raise ModelOutputError('native tool arguments must be a JSON object')
            calls.append({'name': raw['function']['name'], 'args': args, 'id': raw['id'], 'type': 'tool_call'})
        if len(calls) > 1 and any(c['name'] == 'submit_expert_result' for c in calls):
            raise ModelOutputError('submit_expert_result must be the only call in its turn')
        message = AIMessage(content=response.get('content') or '', tool_calls=calls,
            additional_kwargs={k: response[k] for k in ('reasoning_content', 'reasoning_complete') if k in response},
            response_metadata={'model': self.backend.model, 'audit_call_id': call_id})
        return ChatResult(generations=[ChatGeneration(message=message)])
