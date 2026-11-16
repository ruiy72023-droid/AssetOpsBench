import copy
import json
from pathlib import Path
import sqlite3

import httpx
import pytest

from industrial_agent import calibration_batch as batch,contract_probe as probe,spending
from industrial_agent.api_config import MODELS
from industrial_agent.spending_reconciliation import calibration_history_snapshot
from tests.industrial.test_spending import setup


def prepared(tmp_path,monkeypatch):
    monkeypatch.setattr(batch,'ROOT',tmp_path)
    jobs=tmp_path/'artifacts/industrial/api_efficiency_audit_20261108/controlled_candidate_judge_batch_final_v2/jobs.jsonl'
    jobs.parent.mkdir(parents=True)
    body={'model':MODELS['judge'],'max_tokens':1024,'stream':False,'temperature':0,
        'thinking':{'type':'enabled'},'reasoning_effort':'max','response_format':{'type':'json_object'},
        'messages':[{'role':'system','content':'Synthetic Judge check.'},{'role':'user','content':json.dumps({'pool':{},'decisions':[{'row':328,'state_field_refs':{'evidence':{'e1':'pool_ref'}}}]})}]}
    jobs.write_text(json.dumps({**body,'status':'eligible_pending_provider_cap_validation','row_0based':328,'sample_hash':'synthetic_sample'})+'\n')
    archive=tmp_path/'artifacts/industrial/expert_context_improvement_20261108/source_archive.json';archive.parent.mkdir(parents=True)
    archive.write_text(json.dumps({'fake_sha':{'source_id':'official_fixture','evidence_id':'e1','content_hash':'fixture_version',
        'original_text':'Exact original Cnd != cnd; Pump #1; 19200 kBs. '*100}}))
    cfg=setup(tmp_path,monkeypatch,paid_api_enabled=False,max_calls=20,batch_token_limit=500000,max_inflight=1,
        complete_task_envelope_required=True,allowed_models=list(MODELS.values()),total_output_limit_validated_models=[],
        generation_calibration_required=True,generation_calibrations={})
    old=spending._reserve_controlled(cfg,MODELS['experts'],1500,2048,[],{'max_tokens':2048},purpose='judge',request_scope='synthetic_old')
    spending.settle(old,None,429,failure_reason='RuntimeError')
    d=tmp_path/'batch';d.mkdir();plan=batch.build_plan();plan['probe_session_id']='a'*32
    (d/'plan.json').write_text(json.dumps(plan))
    (d/'authorization.json').write_text(json.dumps({'schema':'industrial_fixed_probe_authorization_v1','approved':False,'plan_sha256':probe.sha(plan),'max_calls':3,'reservation_limit':plan['reservation_limit'],'expires_unix':__import__('time').time().__int__()+86400}))
    p=d/'authorization.json';auth=json.loads(p.read_text());auth.update(approved=True,approval_reference='synthetic finite calibration authorization')
    with sqlite3.connect(cfg['ledger_path']) as db:auth['calibration_history']=calibration_history_snapshot(db,cfg)
    p.write_text(json.dumps(auth))
    return cfg,d


def mocked(monkeypatch,plan,failure=None):
    requests=[];by_model={c['body']['model']:c for c in plan['cases']}
    def handle(request):
        requests.append(request);body=json.loads(request.content);case=by_model[body['model']]
        message={'role':'assistant','content':None};finish='stop'
        if case['case_id']=='teacher_native':
            finish='tool_calls';message['tool_calls']=[{'id':'native','type':'function','function':{'name':'synthetic_echo','arguments':'{"value":7}'}}]
        elif case['case_id']=='judge_candidate':message['content']=json.dumps({'row':328,'verdict':'uncertain','reason':'fixture only','evidence_refs':['e1']})
        else:message['content']=json.dumps(case['validation']['expected'])
        if failure==case['case_id']:finish='length'
        return httpx.Response(200,request=request,json={'model':body['model'],'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
            'choices':[{'finish_reason':finish,'message':message}]})
    real=httpx.Client
    monkeypatch.setattr(probe,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(probe,'credential',lambda *args:'secret-placeholder-not-in-source')
    return requests


def test_old_mixed_batch_cannot_execute_or_read_credentials(tmp_path,monkeypatch):
    cfg,d=prepared(tmp_path,monkeypatch)
    monkeypatch.setattr(probe,'credential',lambda *args:pytest.fail('retired plan must stop before key access'))
    with pytest.raises(spending.SpendingBlocked,match='retired'):probe.run(d)
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0]==1


def test_old_mixed_preparation_is_explicitly_retired(tmp_path,monkeypatch):
    with pytest.raises(spending.SpendingBlocked,match='retired'):
        probe.prepare(tmp_path/'retired',calibration=True)
    assert not (tmp_path/'retired').exists()


def test_plan_or_authorization_cannot_expand_the_reviewed_calibration(tmp_path,monkeypatch):
    _,d=prepared(tmp_path,monkeypatch);p=d/'authorization.json';auth=json.loads(p.read_text());auth['max_calls']=4;p.write_text(json.dumps(auth))
    with pytest.raises(spending.SpendingBlocked):probe.authorize_request(d,'teacher_native')


def test_context_validator_rejects_case_permission_or_source_mutations(tmp_path,monkeypatch):
    _,d=prepared(tmp_path,monkeypatch);case=json.loads((d/'plan.json').read_text())['cases'][2]
    value=case['validation']['expected'];batch.validate_response(case,{'content':json.dumps(value)})
    for field,value2 in [('write_allowed',True),('write_allowed',0),('source_version','wrong'),('quote','Changed source')]:
        bad={**value,field:value2}
        with pytest.raises(ValueError):batch.validate_response(case,{'content':json.dumps(bad)})


@pytest.mark.parametrize('status',['insufficient_output_budget','model_mismatch_and_truncated_output'])
def test_known_truncated_judge_case_is_not_prepared_again(tmp_path,monkeypatch,status):
    from industrial_agent.api_config import PROFILE_SHA256
    cfg,d=prepared(tmp_path,monkeypatch)
    cfg['generation_calibration_findings']={'judge':{'status':status,
        'model':MODELS['judge'],'api_profile_sha256':PROFILE_SHA256,'sample_hash':'synthetic_sample','max_tokens':1024}}
    (tmp_path/'control.json').write_text(json.dumps(cfg))
    with pytest.raises(spending.SpendingBlocked,match='known truncated'):batch.build_plan()
