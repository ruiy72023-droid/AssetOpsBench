import json

import pytest

from industrial_agent.provider import assemble_sse,decode


def response(finish="stop",calls=None,usage=None):
    return {"choices":[{"finish_reason":finish,"message":{"role":"assistant","content":"OK","tool_calls":calls}}],"usage":usage}


def test_usage_missing_is_unknown():
    _,usage=decode(response())
    assert usage is None


@pytest.mark.parametrize("finish",["length",None,"content_filter"])
def test_truncated_proposal_rejected(finish):
    with pytest.raises(ValueError):decode(response(finish))


def test_duplicate_tool_call_identity_rejected():
    call={"id":"same","type":"function","function":{"name":"read","arguments":"{}"}}
    with pytest.raises(ValueError):decode(response("tool_calls",[call,call]))


def test_stream_missing_done_rejected():
    lines=['data: '+json.dumps({"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":"stop"}]})]
    with pytest.raises(ValueError):assemble_sse(lines)
    assert assemble_sse(lines+['data: [DONE]'])["choices"][0]["message"]["content"]=="OK"


def test_fragmented_tool_arguments_only_exposed_when_complete():
    chunks=[{"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"read","arguments":"{"}}]}}]},
            {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":'"asset":"SIM_CHILLER_01"}'}}]},"finish_reason":"tool_calls"}]}]
    lines=['data: '+json.dumps(c) for c in chunks]+['data: [DONE]']
    d=assemble_sse(lines)
    m,_=decode(d)
    assert json.loads(m["tool_calls"][0]["function"]["arguments"])["asset"]=="SIM_CHILLER_01"


def test_reported_usage_survives_incomplete_response():
    from industrial_agent.provider import read_usage
    data=response('length',usage={'prompt_tokens':12,'completion_tokens':8192,'total_tokens':8204})
    assert read_usage(data)['total_tokens']==8204
    with pytest.raises(ValueError):decode(data)
    assert read_usage({'usage':{'prompt_tokens':True,'completion_tokens':1,'total_tokens':2}}) is None


@pytest.mark.parametrize('error_type',['team_model_access_denied','secret-placeholder-for-test'])
def test_access_denial_is_diagnosable_without_logging_echoed_credentials(tmp_path,monkeypatch,error_type):
    import httpx
    import industrial_agent.provider as provider
    secret='secret-placeholder-for-test'
    monkeypatch.setattr(provider,'credential',lambda *args:secret)
    control=tmp_path/'control.json'
    control.write_text(json.dumps({'paid_api_enabled':True,'batch_id':'test','batch_token_limit':100000,'max_calls':3,
                                  'max_input_bytes':64000,'max_output_tokens':2048,'allowed_models':['deepseek-flash'],
                                  'total_output_limit_validated_models':['deepseek-flash','glm-5.3'],'ledger_path':str(tmp_path/'ledger.sqlite'),'receipt_directory':str(tmp_path/'receipts')}))
    monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL',str(control))
    real_client=httpx.Client
    transport=httpx.MockTransport(lambda request:httpx.Response(403,json={'error':{'type':error_type,'message':secret}},request=request))
    def client(*args,**kwargs):
        kwargs['transport']=transport
        return real_client(*args,**kwargs)
    monkeypatch.setattr(provider,'Client',client)
    path=tmp_path/'api.jsonl';p=provider.Provider('deepseek-flash',path)
    with pytest.raises(httpx.HTTPStatusError):p.chat([{'role':'user','content':'public probe'}])
    assert secret not in path.read_text()
    event=next(e for e in map(json.loads,path.read_text().splitlines()) if e['kind']=='http_error')
    assert event['remote_error_type']==('team_model_access_denied' if error_type=='team_model_access_denied' else None)
    assert len(event['response_sha256'])==64 and event['usage'] is None


def test_project_pause_blocks_provider_before_any_network_client(tmp_path,monkeypatch):
    import industrial_agent.provider as provider
    from industrial_agent.spending import SpendingBlocked
    control=tmp_path/'control.json';control.write_text(json.dumps({'paid_api_enabled':False}))
    monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL',str(control))
    monkeypatch.setattr(provider,'credential',lambda *args:'mock-secret')
    def forbidden(*args,**kwargs):raise AssertionError('network client must not be opened')
    monkeypatch.setattr(provider,'Client',forbidden)
    p=provider.Provider('deepseek-flash',tmp_path/'api.jsonl')
    with pytest.raises(SpendingBlocked,match='paused'):p.chat([{'role':'user','content':'test'}])
    assert p.calls==0
    events=list(map(json.loads,p.trace.read_text().splitlines()))
    assert events[-1]['kind']=='spending_blocked' and events[-1]['network_request_sent'] is False


@pytest.mark.parametrize('entry',['probe_api','probe_streaming','probe_context'])
def test_legacy_probe_entries_stop_before_creating_paid_batch(tmp_path,monkeypatch,entry):
    import industrial_agent.provider as provider
    from industrial_agent.spending import SpendingBlocked
    control=tmp_path/'control.json';control.write_text(json.dumps({'paid_api_enabled':False}))
    monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL',str(control))
    out=tmp_path/'probe'
    with pytest.raises(SpendingBlocked):getattr(provider,entry)(out)
    assert not out.exists()


@pytest.mark.parametrize('maximum',[512,1024])
def test_serialized_wire_limit_and_over_cap_response_rejected_and_next_call_blocked(tmp_path,monkeypatch,maximum):
    import httpx
    import industrial_agent.provider as provider
    from industrial_agent.spending import SpendingBlocked
    control=tmp_path/'control.json'
    control.write_text(json.dumps({'paid_api_enabled':True,'batch_id':'test','batch_token_limit':100000,'max_calls':3,
        'max_input_bytes':64000,'max_output_tokens':2048,'allowed_models':['glm-5.3'],
        'total_output_limit_validated_models':['deepseek-flash','glm-5.3'],'ledger_path':str(tmp_path/'ledger.sqlite'),'receipt_directory':str(tmp_path/'receipts')}))
    monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL',str(control))
    monkeypatch.setattr(provider,'credential',lambda *args:'mock-secret')
    calls=[]
    def handle(request):
        body=json.loads(request.content);calls.append(body)
        assert body['max_tokens']==maximum
        assert 'max_completion_tokens' not in body and 'max_output_tokens' not in body
        data=response(usage={'prompt_tokens':30074,'completion_tokens':17548,'total_tokens':47622,
                             'completion_tokens_details':{'reasoning_tokens':17362}})
        data['model']='glm-5.3'
        return httpx.Response(200,json=data,request=request)
    real_client=httpx.Client
    def client(*args,**kwargs):
        kwargs['transport']=httpx.MockTransport(handle);return real_client(*args,**kwargs)
    monkeypatch.setattr(provider,'Client',client)
    p=provider.Provider('glm-5.3',tmp_path/'api.jsonl',max_tokens=2048)
    with pytest.raises(provider.OutputLimitExceeded):p.chat([{'role':'user','content':'public'}],max_tokens=maximum)
    assert p.last_usage['completion_tokens']==17548  # Preserve charge, never relabel as zero.
    with pytest.raises(SpendingBlocked,match='halted'):p.chat([{'role':'user','content':'public'}],max_tokens=maximum)
    assert len(calls)==1
    events=list(map(json.loads,p.trace.read_text().splitlines()))
    assert any(e['kind']=='wire_request_verified' and e['max_tokens']==maximum for e in events)
    assert not any(e['kind']=='response' for e in events)
    import sqlite3
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        assert db.execute('SELECT actual FROM reservations').fetchone()[0]==47622


@pytest.mark.parametrize('options',[{'max_completion_tokens':2048},{'max_output_tokens':2048},{'n':2}])
def test_unverified_conflicting_limit_or_multiple_completions_never_sent(tmp_path,monkeypatch,options):
    import industrial_agent.provider as provider
    monkeypatch.setattr(provider,'credential',lambda *args:'mock-secret')
    def forbidden(*a,**k):raise AssertionError('must reject before spending or network')
    monkeypatch.setattr(provider,'reserve',forbidden)
    p=provider.Provider('glm-5.3',tmp_path/'api.jsonl',max_tokens=1024)
    with pytest.raises(ValueError):p.chat([{'role':'user','content':'public'}],**options)
