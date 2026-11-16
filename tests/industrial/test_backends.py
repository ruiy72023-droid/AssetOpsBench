import json

import httpx
import pytest

from industrial_agent.backends import ScriptedBackend, LocalHTTPBackend


def test_scripted_is_explicit_and_not_an_api_response(tmp_path):
    backend=ScriptedBackend([{'role':'assistant','content':'synthetic test'}],tmp_path/'scripted.jsonl')
    message,usage=backend.chat([{'role':'user','content':'unit test'}])
    assert message['content']=='synthetic test' and usage['total_tokens']==0
    rows=[json.loads(line) for line in backend.trace.read_text().splitlines()]
    assert all(row['backend']=='scripted' for row in rows)
    assert not any(row['kind']=='response' for row in rows)
    assert rows[-1]['external_api_called'] is False


def test_local_contract_rejects_wrong_model_without_fallback(tmp_path):
    seen=[]
    def server(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200,json={'model':'wrong_model','choices':[{'message':{'role':'assistant','content':'test'},'finish_reason':'stop'}]})
    backend=LocalHTTPBackend('expected_model','http://127.0.0.1:8000/v1',tmp_path/'local.jsonl',transport=httpx.MockTransport(server))
    with pytest.raises(ValueError):backend.chat([{'role':'user','content':'unit test'}])
    assert len(seen)==1 and seen[0]['max_tokens']==2048
    with pytest.raises(ValueError):LocalHTTPBackend('model','https://remote.invalid/v1',tmp_path/'remote.jsonl')
