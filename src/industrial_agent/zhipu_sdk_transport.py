"""Pinned official SDK for Judge only; raw responses retain project cost guards."""
import copy
import hashlib
import importlib.metadata
import json
from pathlib import Path

SDK_VERSION='0.2.3'


def sdk_provenance():
    import zai
    version=importlib.metadata.version('zai-sdk')
    if version!=SDK_VERSION:raise RuntimeError('unreviewed Zhipu SDK version')
    root=Path(zai.__file__).parent
    names=('_client.py','api_resource/chat/completions.py','core/_http_client.py')
    return {'package':'zai-sdk','version':version,'source_sha256':{
        name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}}


def normalize_body(body):
    """Account for SDK 0.2.3 rewrites BEFORE reserving or approving exact wire."""
    sdk_provenance()
    b=copy.deepcopy(body)
    if b['model']!='glm-5.2' or b.get('stream') is not False:
        raise ValueError('official SDK lane is non-streaming glm-5.2 only')
    if b.get('temperature') is not None:
        if b['temperature']<=0:b.update(temperature=0.01,do_sample=False)
        elif b['temperature']>=1:b['temperature']=0.99
    if b.get('top_p') is not None:b['top_p']=min(0.99,max(0.01,b['top_p']))
    b.setdefault('response_format',None)
    return b


def post(client,endpoint,key,body,timeout):
    """Call official create(); let existing raw JSON/usage/model guards decide.

    SDK HTTP errors still return their original response for durable settlement.
    Parser failures with a response also preserve raw usage rather than losing it.
    Request hooks reject SDK wire changes before network; no retry or fallback.
    """
    from zai import ZhipuAiClient
    sdk_provenance()
    expected=normalize_body(body)
    captured=[];read_audit={}
    def verify(request):
        if str(request.url)!=endpoint or json.loads(request.content)!=expected:
            raise ValueError('SDK request endpoint/body changed before send')
    def capture(response):
        response.read();captured.append(response)
        read_audit['raw_body_sha256_before_sdk_parse']=hashlib.sha256(response.content).hexdigest()
        try:decoded=json.loads(response.content)
        except (ValueError,UnicodeError):decoded=None
        read_audit['raw_outer_model_before_sdk_parse']=decoded.get('model') if isinstance(decoded,dict) else None
    request_hooks=client.event_hooks['request'];response_hooks=client.event_hooks['response']
    request_hooks.append(verify);response_hooks.append(capture)
    try:
        sdk=ZhipuAiClient(api_key=key,base_url=endpoint.removesuffix('/chat/completions'),
            max_retries=0,http_client=client,timeout=timeout,disable_token_cache=True)
        try:
            parsed=sdk.chat.completions.create(**copy.deepcopy(expected))
            read_audit['sdk_object_model']=getattr(parsed,'model',None)
            read_audit['sdk_parse_error_kind']=None
        except Exception as error:
            if not captured:raise
            read_audit['sdk_object_model']=None
            read_audit['sdk_parse_error_kind']=type(error).__name__
        if len(captured)!=1:raise RuntimeError('SDK must perform exactly one HTTP request')
        response=captured[0]
        read_audit['raw_body_sha256_after_sdk_parse']=hashlib.sha256(response.content).hexdigest()
        read_audit['raw_body_unchanged_by_sdk']=(read_audit['raw_body_sha256_before_sdk_parse']==read_audit['raw_body_sha256_after_sdk_parse'])
        response.extensions['industrial_response_read']=read_audit
        return response
    finally:
        request_hooks.remove(verify);response_hooks.remove(capture)
