"""Exact-model OpenAI-compatible API transport; no automatic retries/fallbacks."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import time
import httpx
from httpx import Client

from .audit import stamp
from .spending import reserve,settle,SpendingBlocked,control as spending_preflight


from .api_config import API, MODELS, CHAT_URL, KEY_PATH, provenance,endpoint_for_model,route_for_model,generation_for_model
from .api_sizing import consistent_usage


def credential(model=None):
    route=route_for_model(model) if model is not None else API
    key = os.getenv(route['key_env'])
    if not key:
        p = KEY_PATH if route is API else Path(route['key_file'])
        if p.stat().st_mode & 0o077:
            raise PermissionError("credential file must be private")
        key = p.read_text().strip()
    if not key:
        raise ValueError("empty API credential")
    if any(c.isspace() for c in key):
        raise ValueError("API credential must be a single token")
    return key


def read_usage(data):
    usage=data.get('usage')
    return usage if consistent_usage(usage) else None


class OutputLimitExceeded(RuntimeError):
    """A provider violated the requested total-output contract; no action exposed."""


class UsageUnverified(RuntimeError):
    """Never continue a paid chain when its usage cannot be reconciled."""


class IncompleteResponseError(ValueError):
    def __init__(self, finish_reason, *, refused=False):
        self.finish_reason=finish_reason
        self.refused=refused
        reason='explicit_refusal' if refused else str(finish_reason)
        super().__init__('Model response not executable: finish_reason='+reason+
            ('. Output was truncated; no action dispatched. Return shorter complete JSON, omitting unused fields.' if finish_reason=='length' and not refused else '. No action dispatched.'))


def decode(data, *, validate_tool_arguments=True):
    choices = data.get("choices", [])
    if len(choices) != 1:
        raise ValueError("one complete choice required")
    c = choices[0]
    m = c["message"]
    if c.get("finish_reason") not in ("stop", "tool_calls") or m.get("refusal"):
        raise IncompleteResponseError(c.get("finish_reason"),refused=bool(m.get("refusal")))
    seen = set()
    for call in m.get("tool_calls") or []:
        if call.get("type") != "function" or not call.get("id") or call["id"] in seen:
            raise ValueError("invalid/duplicate tool call identity")
        seen.add(call["id"])
        function=call.get("function", {})
        if not function.get("name") or not isinstance(function.get("arguments"),str):
            raise ValueError("invalid tool call")
        # Agent runtimes with an explicit bounded-feedback protocol may defer
        # argument parsing to their schema gate. Never repair or dispatch here.
        if validate_tool_arguments and not isinstance(json.loads(function["arguments"]),dict):
            raise ValueError("invalid tool call")
    if bool(seen) != (c["finish_reason"] == "tool_calls"):
        raise ValueError("tool/finish mismatch")
    usage = read_usage(data)
    return m, usage


class Provider:
    backend='api'
    def __init__(self, model, trace, max_tokens=None, timeout=None):
        if model not in MODELS.values():
            raise ValueError('model not in current Zhipu profile; old paid queues cannot resume')
        from .config import load_budget
        budget,source=load_budget()
        self.defer_tool_arguments=budget['generation'].get('tool_argument_validation')=='runtime_bounded_feedback_v1'
        self.model, self.trace = model, Path(trace)
        self.chat_url=endpoint_for_model(model)
        self.max_tokens = max_tokens if max_tokens is not None else budget["generation"]["expert_max_new_tokens"]
        self.timeout = timeout if timeout is not None else budget["timeouts_seconds"]["model_or_long_retrieval"]
        self.trace.parent.mkdir(parents=True, exist_ok=True)
        self.last_usage = None
        self.calls = 0
        if self.trace.exists():
            for line in self.trace.read_text().splitlines():
                try:self.calls=max(self.calls,json.loads(line).get('request',0))
                except ValueError:pass
        self.event({"kind":"configuration","api":provenance(),"budget":budget,"budget_source":source,
                    "effective_endpoint":self.chat_url,"effective_output_max_tokens":self.max_tokens,"effective_timeout_seconds":self.timeout,
                    "task_dispatcher_counters":"enforced by Runtime Meter for online tasks; standalone probes do not have task scope",
                    "spending_authorization":"persistent_project_control_required_user_requested_cost_reduction","price_configuration":"unavailable_cost_unknown"})

    def event(self, data):
        with self.trace.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": stamp(), **data}, ensure_ascii=False) + "\n")

    def chat(self, messages, **options):
        self.last_usage=None
        self.last_request_sent=False
        task_scope=options.pop('_task_scope',None)
        purpose=options.pop('_purpose',None) or ('judge' if self.model==MODELS['judge'] else 'teacher_coordinator' if self.model==MODELS['teacher'] else 'expert')
        wire=[]
        for message in messages:
            clean={k:v for k,v in message.items() if k in {'role','content','tool_calls','tool_call_id','name','reasoning_content'}}
            if clean.get('tool_calls'):
                clean['tool_calls']=[{k:v for k,v in call.items() if k in {'id','type','function'}} for call in clean['tool_calls']]
            wire.append(clean)
        body = {"model": self.model, "messages": wire, "max_tokens": self.max_tokens,
                "stream": False, "temperature": API.get('model_routes',{}).get(self.model,{}).get('temperature',0), **generation_for_model(self.model), **options}
        if body["model"] != self.model:
            raise ValueError("model override forbidden")
        if "max_completion_tokens" in body or "max_output_tokens" in body:
            raise ValueError("unverified alternative output-limit parameters forbidden; resolve provider contract first")
        if body.get("n",1)!=1:
            raise ValueError("only one completion is budgeted")
        if body.get('stream') is not False:
            raise ValueError('chat() requires non-streaming; use the separately validated streaming path')
        if body.get('thinking') != generation_for_model(self.model)['thinking'] or body.get('reasoning_effort') != generation_for_model(self.model)['reasoning_effort']:
            raise ValueError('reasoning settings differ from frozen API profile')
        if body.get('tool_choice', 'auto') != 'auto':
            raise ValueError('Zhipu documented tool_choice supports auto only')
        try:
            spending_preflight()
        except SpendingBlocked as error:
            self.event({'kind':'spending_blocked','reason':str(error),'network_request_sent':False})
            raise
        if self.model==MODELS['judge']:
            from .deepseek_transport import normalize_body
            body=normalize_body(body)
        key = credential(self.model)
        scope='offline_judge' if purpose=='judge' else str(self.trace.resolve())
        try:reservation=reserve(self.model,wire,body,purpose=purpose,request_scope=scope,task_scope=task_scope)
        except SpendingBlocked as error:
            self.event({'kind':'spending_blocked','reason':str(error),'network_request_sent':False})
            raise
        self.calls += 1
        started = time.monotonic()
        http_status=None
        failure_reason=None
        self.event({"kind": "request", "request": self.calls, "payload": body})
        try:
            with Client(timeout=self.timeout, transport=httpx.HTTPTransport(retries=0),
                              **({'trust_env':False,'follow_redirects':False} if self.model==MODELS['judge'] else {})) as client:
                self.last_request_sent=True
                if self.model==MODELS['judge']:
                    from .deepseek_transport import post
                    r=post(client,self.chat_url,key,body,self.timeout)
                else:
                    r = client.post(self.chat_url,
                        headers={"Authorization": "Bearer " + key}, json=body)
            self.event({"kind":"wire_request_verified","request":self.calls,
                        "body_sha256":hashlib.sha256(r.request.content).hexdigest(),"endpoint":str(r.request.url),
                        "max_tokens":json.loads(r.request.content).get("max_tokens")})
            http_status=r.status_code
            if r.status_code != 200:
                # Never log response bodies which might echo credentials.
                remote_type=None
                try:
                    error=r.json().get('error',{})
                    candidate=error.get('type') if isinstance(error,dict) else None
                    if candidate in {'team_model_access_denied','invalid_api_key','insufficient_quota',
                                     'rate_limit_exceeded','context_length_exceeded'}:
                        remote_type=candidate
                except (ValueError,AttributeError):pass
                self.event({"kind": "http_error", "request": self.calls, "status": r.status_code,
                            "remote_error_type":remote_type,"response_sha256":hashlib.sha256(r.content).hexdigest(),
                            "usage": None, "seconds": time.monotonic() - started})
                r.raise_for_status()
            data = r.json();self.last_usage=read_usage(data)
            self.event({'kind':'raw_response','request':self.calls,'data':data,'validated_usage':self.last_usage,'seconds':time.monotonic()-started})
            if self.last_usage is None:
                raise UsageUnverified('missing or inconsistent usage; batch halted, reconcile before any further paid request')
            if self.last_usage and self.last_usage["completion_tokens"]>body["max_tokens"]:
                self.event({"kind":"output_limit_violation","request":self.calls,"requested_max_tokens":body["max_tokens"],
                            "reported_completion_tokens":self.last_usage["completion_tokens"],"action_exposed":False})
                raise OutputLimitExceeded("provider reported total completion tokens above requested cap; batch halted, no action exposed")
            if data.get('model')!=self.model:
                self.event({'kind':'model_identity_mismatch','request':self.calls,'expected_model':self.model,'response_model':data.get('model'),'validated_usage':self.last_usage})
                raise ValueError('API returned a different or missing model identity')
            message, usage = decode(data,validate_tool_arguments=not (self.defer_tool_arguments and purpose.startswith('expert')))
            if not message.get('tool_calls') and not (message.get('content') or '').strip():
                raise IncompleteResponseError('empty_visible_output')
            ratio=reservation['config'].get('output_utilization_warning_ratio',0.9)
            if self.last_usage['completion_tokens']>=body['max_tokens']*ratio:
                self.event({'kind':'output_utilization_warning','request':self.calls,
                            'requested_max_tokens':body['max_tokens'],
                            'reported_completion_tokens':self.last_usage['completion_tokens'],
                            'warning_ratio':ratio,'response_discarded':False,
                            'automatic_retry':False,'automatic_budget_increase':False})
            self.event({"kind": "response", "request": self.calls, "response_model": data.get("model"),
                        "data": data, "validated_usage": usage, "cost": None,
                        "seconds": time.monotonic() - started})
            return message, usage
        except Exception as e:
            failure_reason=type(e).__name__
            self.event({"kind": "failure", "request": self.calls, "error_kind": type(e).__name__,
                        "usage": self.last_usage, "validated_usage":self.last_usage, "seconds": time.monotonic() - started})
            raise
        finally:
            settlement=settle(reservation,self.last_usage,http_status,failure_reason=failure_reason)
            if settlement and settlement.get('halt_reason') and failure_reason is None:
                raise SpendingBlocked('settlement halted; no business action exposed')


def probe_api(output_dir):
    spending_preflight()  # no legacy paid probes while project is paused
    raise SpendingBlocked('legacy multi-call probe disabled; use an explicit tiny serial calibration protocol')
    from .audit import save
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    results = []
    tool = {"type": "function", "function": {"name": "synthetic_echo",
            "description": "Synthetic read-only interface probe, no business effect.",
            "parameters": {"type": "object", "properties": {"value": {"type": "string"}},
                           "required": ["value"], "additionalProperties": False}}}
    for role, model in MODELS.items():
        p = Provider(model, output_dir / f"{role}.jsonl")
        row = {"role": role, "requested_model": model, "max_tokens_parameter": 8192,
               "native_tool_loop": False, "structured_json": False, "synthetic": True}
        try:
            messages = [{"role": "user", "content": "Call synthetic_echo with value industrial_probe. Do not invent the tool result."}]
            m, u = p.chat(messages, tools=[tool], tool_choice='auto')
            calls = m.get("tool_calls") or []
            if len(calls) != 1 or calls[0]["function"]["name"] != "synthetic_echo" or json.loads(calls[0]["function"]["arguments"]) != {"value": "industrial_probe"}:
                raise ValueError("probe tool mismatch")
            messages.append(m)
            messages.append({"role": "tool", "tool_call_id": calls[0]["id"], "content": '{"observed":"industrial_probe","synthetic":true}'})
            final, _ = p.chat(messages)
            if not final.get("content") or "industrial_probe" not in final["content"]:
                raise ValueError("tool result not grounded")
            row["native_tool_loop"] = True
            m, _ = p.chat([{"role": "user", "content": 'Return only the JSON object {"ok":true,"synthetic":true}.'}], response_format={"type": "json_object"})
            row["structured_json"] = json.loads(m["content"]) == {"ok": True, "synthetic": True}
            row["error_kind"] = None
        except Exception as e:
            row["error_kind"] = type(e).__name__
        row["requests"] = p.calls
        row["streaming"] = "not_yet_tested"
        row["32768_context"] = "not_yet_tested"
        results.append(row)
        save(output_dir / f"{role}.summary.json", row)
    save(output_dir / "summary.json", results)
    return results


def assemble_sse(lines):
    """Accept only a complete OpenAI SSE response; never expose partial tools."""
    finished, done, usage, model = None, False, None, None
    content, tools = [], {}
    for line in lines:
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            raise ValueError("unexpected SSE line")
        raw = line[5:].strip()
        if raw == "[DONE]":
            done = True
            break
        d = json.loads(raw)
        model = d.get("model", model)
        if d.get("usage"):
            usage = d["usage"]
        for c in d.get("choices", []):
            if c.get("index", 0) != 0:
                raise ValueError("unexpected choice index")
            delta = c.get("delta") or {}
            if delta.get("refusal"):
                raise ValueError("refused stream")
            if delta.get("content"):
                content.append(delta["content"])
            for t in delta.get("tool_calls") or []:
                a = tools.setdefault(t["index"], {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if t.get("id"):
                    a["id"] += t["id"]
                if t.get("type") and t["type"] != "function":
                    raise ValueError("unsupported stream tool type")
                for k in ["name", "arguments"]:
                    a["function"][k] += t.get("function", {}).get(k, "")
            if c.get("finish_reason"):
                if finished is not None:
                    raise ValueError("duplicate finish")
                finished = c["finish_reason"]
    if not done or finished is None:
        raise ValueError("incomplete SSE; no proposal may execute")
    message = {"role": "assistant", "content": "".join(content) or None}
    if tools:
        message["tool_calls"] = [tools[i] for i in sorted(tools)]
    data = {"model": model, "choices": [{"message": message, "finish_reason": finished}], "usage": usage}
    decode(data)
    return data


def probe_streaming(output_dir):
    spending_preflight()  # no legacy paid probes while project is paused
    raise SpendingBlocked('legacy streaming probe disabled; preserve raw usage before any future streaming validation')
    from .audit import save
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    key, rows = credential(model), []
    from .config import load_budget
    budget,_=load_budget()
    for role, model in MODELS.items():
        body = {"model": model, "messages": [{"role": "user", "content": "Reply exactly industrial_stream_probe."}],
                "max_tokens": budget["generation"]["coordinator_max_new_tokens"], "temperature": 0, "stream": True, **API['generation']}
        row = {"model": model, "role": role, "at": stamp(), "request": body}
        reservation=reserve(model,body["messages"],body)
        try:
            with Client(timeout=900, transport=httpx.HTTPTransport(retries=0)) as c:
                with c.stream("POST", endpoint_for_model(model),
                    headers={"Authorization": "Bearer " + key}, json=body) as r:
                    row["status_code"] = r.status_code
                    r.raise_for_status()
                    lines = list(r.iter_lines())
            row["response"] = assemble_sse(lines)
            usage=read_usage(row["response"])
            if usage and usage["completion_tokens"]>body["max_tokens"]:
                raise OutputLimitExceeded("stream provider reported total output above request cap")
            row["complete"] = True
            row["cost"] = None
        except Exception as e:
            row["complete"] = False
            row["error_kind"] = type(e).__name__
        finally:
            settle(reservation,read_usage(row.get("response",{})),row.get("status_code"))
        save(output_dir / f"{role}.json", row)
        rows.append({"role": role, "model": model, "complete": row["complete"], "error_kind": row.get("error_kind")})
    save(output_dir / "summary.json", rows)
    return rows


def probe_context(output_dir):
    spending_preflight()  # no legacy paid probes while project is paused
    raise SpendingBlocked('legacy parallel context probe disabled; calibrate exact input and output budgets serially')
    from concurrent.futures import ThreadPoolExecutor
    from .audit import save
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=False)
    content="Synthetic context capacity probe, no tools. Read the following repeated facts, then respond exactly OK.\n" + "synthetic_field=1; "*5000
    def check(item):
        role,model=item
        provider=Provider(model,output_dir/f"{role}.jsonl")
        row={"role":role,"model":model,"requested_output_tokens":8192,"context_verified":False}
        try:
            m,u=provider.chat([{"role":"user","content":content}])
            row["reported_usage"]=u
            row["observed_input_plus_requested_output"]=(u["prompt_tokens"]+8192) if u else None
            row["context_verified"]=bool(u and u["prompt_tokens"]+8192>=32768 and m.get("content"))
        except Exception as e:row["error_kind"]=type(e).__name__
        save(output_dir/f"{role}.summary.json",row)
        return row
    with ThreadPoolExecutor(max_workers=3) as pool:rows=list(pool.map(check,MODELS.items()))
    save(output_dir/"summary.json",rows)
    return rows
