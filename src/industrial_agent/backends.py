"""Common API/local/scripted chat contract; scripted outputs stay identifiable."""
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
import json
from urllib.parse import urlparse

import httpx

from .audit import stamp
from .config import load_budget
from .provider import IncompleteResponseError, decode, read_usage


class ChatBackend(Protocol):
    model:str
    max_tokens:int
    trace:Path
    def chat(self,messages:list[dict],**options)->tuple[dict,dict|None]:...


class ScriptedBackend:
    """Deterministic unit-test backend. Never credited as an API/model demo."""
    backend='scripted'
    def __init__(self,replies,trace):
        self.replies=iter(replies);self.trace=Path(trace);self.trace.parent.mkdir(parents=True,exist_ok=True)
        self.model='SCRIPTED_TEST_ONLY';self.max_tokens=load_budget()[0]['generation']['expert_max_new_tokens'];self.calls=0

    def event(self,**data):
        with self.trace.open('a') as stream:stream.write(json.dumps({'at':stamp(),'backend':'scripted',**data},ensure_ascii=False)+'\n')

    def chat(self,messages,**options):
        self.calls+=1;self.event(kind='scripted_request',request=self.calls,messages=messages,options=options)
        reply=next(self.replies)
        message,usage=decode({'choices':[{'message':reply,'finish_reason':'tool_calls' if reply.get('tool_calls') else 'stop'}],
            'usage':{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}})
        self.event(kind='scripted_response',request=self.calls,message=message,usage=usage,external_api_called=False)
        return message,usage


@dataclass(frozen=True)
class LocalChatRequest:
    body: dict
    prompt_tokens: int | None


class LocalHTTPBackend:
    """Client for a separately deployed local OpenAI-compatible model server.

    Client contract tests do not prove that a model server is deployed or that
    the designated coordinator weights were loaded. No remote fallback exists.
    """
    backend='local'
    def __init__(self,model,base_url,trace,*,transport=None,generation_options=None,summary_max_tokens=1024,
                 coordinator_output_reserve=None):
        parsed=urlparse(base_url)
        if parsed.scheme!='http' or parsed.hostname not in {'127.0.0.1','localhost','::1'} or parsed.username or parsed.password:
            raise ValueError('local backend requires an explicit loopback HTTP server without URL credentials')
        self.model=model;self.base_url=base_url.rstrip('/');self.trace=Path(trace);self.trace.parent.mkdir(parents=True,exist_ok=True)
        budget,_=load_budget();self.max_tokens=budget['generation']['expert_max_new_tokens'];self.timeout=budget['timeouts_seconds']['model_or_long_retrieval']
        self.summary_max_tokens=summary_max_tokens
        self.coordinator_output_reserve = (budget['generation']['coordinator_max_new_tokens']
                                           if coordinator_output_reserve is None else coordinator_output_reserve)
        self.last_usage=None
        self.last_request_sent=False
        self.generation_options=generation_options or {}
        self.transport=transport;self.calls=0
        self.event(kind='configuration',backend='local',model=model,endpoint=self.base_url,remote_fallback=False,summary_max_tokens=self.summary_max_tokens,action_max_tokens=self.coordinator_output_reserve)

    def event(self,**data):
        with self.trace.open('a') as stream:stream.write(json.dumps({'at':stamp(),'backend':'local',**data},ensure_ascii=False)+'\n')

    def request_body(self,messages,**options):
        body = {'model': self.model, 'messages': messages, 'max_tokens': self.max_tokens,
                'temperature': 0, 'stream': False, **self.generation_options, **options}
        if self.calls:
            body.pop('seed', None)
        if body['model'] != self.model:
            raise ValueError('model override forbidden')
        return body

    def check_context_capacity(self, body):
        """Count the exact request using the local chat template and tools."""
        if not getattr(self, 'require_token_preflight', False):
            return None
        with httpx.Client(timeout=self.timeout, transport=self.transport, trust_env=False) as client:
            sized = client.post(self.base_url + '/tokenize', json=body)
            sized.raise_for_status()
            count = sized.json()
        prompt_tokens, context = count['prompt_tokens'], count['context']
        if (type(prompt_tokens) is not int or prompt_tokens < 0
                or type(context) is not int or context < 1
                or count.get('model') != self.model):
            raise ValueError('invalid local tokenizer result')
        self.event(kind='local_context_checked', **count, output_reserve=body['max_tokens'])
        if prompt_tokens + body['max_tokens'] > context:
            from .system_agents.context import ContextBudgetExhausted
            raise ContextBudgetExhausted('actual local tokens plus output reserve exceed frozen context')
        return prompt_tokens

    def prepare_request(self, body):
        return LocalChatRequest(body, self.check_context_capacity(body))

    def chat(self, messages, **options):
        self.last_usage = None
        self.last_request_sent = False
        return self.send_request(self.prepare_request(self.request_body(messages, **options)))

    def send_request(self, request):
        self.last_usage = None
        self.last_request_sent = False
        body = request.body
        self.calls += 1
        self.event(kind='local_request', request=self.calls, payload=body)
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport, trust_env=False) as client:
                self.last_request_sent=True
                response=client.post(self.base_url+'/chat/completions',json=body);response.raise_for_status()
            data=response.json();self.last_raw_response=data;self.last_usage=read_usage(data);self.event(kind='local_raw_response',request=self.calls,data=data)
            if data.get('model')!=self.model:raise ValueError('local server returned a different model identity')
            message,usage=decode(data)
            self.event(kind='local_response',request=self.calls,response_model=data['model'],data=data,validated_usage=usage,cost=None)
            return message,usage
        except Exception as error:
            if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
                self.last_request_sent = False
            if isinstance(error, IncompleteResponseError):
                error.usage_verified = (self.last_usage is not None
                                        and self.last_usage['completion_tokens'] <= body['max_tokens'])
            self.event(kind='local_failure', request=self.calls, error_kind=type(error).__name__,
                       usage=self.last_usage)
            raise
