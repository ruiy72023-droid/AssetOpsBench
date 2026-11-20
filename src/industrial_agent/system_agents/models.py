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
from industrial_agent.budget import BudgetExhausted
from industrial_agent.provider import UsageUnverified


class ModelOutputError(ValueError):
    """Known completed model output is unusable; no tool was dispatched."""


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
            raise BudgetExhausted('bounded ' + self.role + ' model turns exhausted')
        self.domain.check_stop()
        wire = wire_messages(messages)
        self.counters['calls'] += 1
        if self.role == 'coordinator':
            self.domain.rt.meter.add(coordinator_steps=1)
        else:
            self.domain.rt.meter.add(expert_steps=1)
        request = {'role': self.role, 'messages': wire, 'tools': self.bound_tools,
                   'max_tokens': self.max_tokens, 'model': self.backend.model,
                   'generation_options': copy.deepcopy(getattr(self.backend, 'generation_options', {})),
                   'delegation_turn': self.counters['calls']}
        call_id = self.domain.audit('model_request', request=request)
        try:
            response = self.domain.rt.meter.chat(self.backend, wire,
                tools=self.bound_tools, tool_choice='auto', max_tokens=self.max_tokens,
                _purpose=getattr(self.backend, 'purpose',
                    'teacher_coordinator' if self.backend.model == 'glm-5.3' else
                    'coordinator' if self.role == 'coordinator' else 'expert'))
        except BaseException as error:
            self.domain.audit('model_failure', call_id=call_id,
                              error_kind=type(error).__name__, error=str(error))
            raise
        usage = getattr(self.backend, 'last_usage', None)
        if usage is None and getattr(self.backend, 'backend', '') != 'scripted':
            raise UsageUnverified('model returned no reconciled usage')
        self.domain.audit('model_response', call_id=call_id, response=response, usage=usage,
                          raw_response=getattr(self.backend, 'last_raw_response', None))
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
