"""DeepSeek documented OpenAI SDK transport; shared raw-response/cost guards."""
import copy
import hashlib
import importlib.metadata
import json
from pathlib import Path



def sdk_provenance():
    import openai
    return {'package':'openai','version':importlib.metadata.version('openai'),
        'client_source_sha256':hashlib.sha256((Path(openai.__file__).parent/'_client.py').read_bytes()).hexdigest()}


def normalize_body(body):
    b=copy.deepcopy(body)
    if b['model']!='deepseek-flash' or b.get('stream') is not False:
        raise ValueError('DeepSeek Judge lane is non-streaming deepseek-flash only')
    # Thinking mode ignores these parameters; do not pretend they take effect.
    for key in ('temperature','do_sample','presence_penalty','frequency_penalty'):
        b.pop(key,None)
    return b


def post(client,endpoint,key,body,timeout):
    """Call official create(); let existing raw JSON/usage/model guards decide.

    SDK HTTP errors still return their original response for durable settlement.
    Parser failures with a response also preserve raw usage rather than losing it.
    Request hooks reject SDK wire changes before network; no retry or fallback.
    """
    from openai import OpenAI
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
        sdk=OpenAI(api_key=key,base_url=endpoint.removesuffix('/chat/completions'),
            max_retries=0,http_client=client,timeout=timeout)
        try:
            options=copy.deepcopy(expected);thinking=options.pop('thinking')
            parsed=sdk.chat.completions.create(**options,extra_body={'thinking':thinking})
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
