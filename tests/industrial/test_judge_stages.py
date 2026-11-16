import json
import base64
import hashlib
from pathlib import Path
import sqlite3

import httpx
import pytest

from industrial_agent import contract_probe as probe,judge_stages as stages,spending
from industrial_agent.api_config import MODELS,endpoint_for_model
from industrial_agent.spending_reconciliation import calibration_history_snapshot
from tests.industrial.test_spending import setup


def configured(tmp_path,monkeypatch):
    monkeypatch.setattr(stages,'credential_binding',lambda *args:{'fixture':'key_revision'})
    cfg=setup(tmp_path,monkeypatch,paid_api_enabled=False,max_calls=20,batch_token_limit=500000,max_inflight=1,
        complete_task_envelope_required=True,allowed_models=list(MODELS.values()),total_output_limit_validated_models=[],
        generation_calibration_required=True,generation_calibrations={})
    cfg['complete_task_envelope_required']=False
    old=spending._reserve_controlled(cfg,MODELS['experts'],1500,2048,[],{'max_tokens':2048},purpose='fixed_contract_probe',request_scope='fixture_old')
    spending.settle(old,None,429,failure_reason='RuntimeError')
    cfg['complete_task_envelope_required']=True
    return cfg


def approved(tmp_path,cfg,stage):
    d=tmp_path/stage;probe.prepare(d,judge_stage=stage)
    p=d/'authorization.json';a=json.loads(p.read_text());a.update(approved=True,approval_reference='synthetic stage approval')
    with sqlite3.connect(cfg['ledger_path']) as db:a['judge_history']=calibration_history_snapshot(db,cfg,allow_failed_diagnostics=True)
    p.write_text(json.dumps(a));return d


def transport(monkeypatch,wrong=False):
    seen=[]
    def handle(request):
        b=json.loads(request.content);seen.append(b)
        assert str(request.url)=='https://api.deepseek.com/chat/completions'
        assert b['model']=='deepseek-flash' and b['max_tokens']==2048
        text='OK' if not b.get('response_format') else json.dumps({'verdict':'error','reason_code':'approval_revoked','evidence_refs':['e_fixture_approval']})
        return httpx.Response(200,request=request,json={'model':'glm-5.3' if wrong else 'deepseek-flash',
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
            'choices':[{'finish_reason':'length' if wrong else 'stop','message':{'role':'assistant','content':text}}]})
    real=httpx.Client
    monkeypatch.setattr(probe,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(probe,'credential',lambda *args:'synthetic-stage-secret')
    return seen


def test_identity_is_small_standard_route_one_request_and_preserves_other_routes(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);d=approved(tmp_path,cfg,'identity');seen=transport(monkeypatch)
    p=json.loads((d/'plan.json').read_text())
    assert len(p['cases'])==1 and p['cases'][0]['input_reserved_bytes']<2048
    assert endpoint_for_model(MODELS['teacher']).endswith('/api/coding/paas/v4/chat/completions')
    result=probe.run(d);assert len(seen)==1 and not result['stopped_on_error']
    assert result['rows'][0]['requested_model']=='deepseek-flash'
    assert result['rows'][0]['response_model']=='deepseek-flash'
    assert result['rows'][0]['model_identity_matches'] is True
    receipt=json.loads(next(d.glob('*_response.json')).read_text())
    assert json.loads(receipt['original_response_text'])==receipt['data']
    raw_body=base64.b64decode(receipt['original_response_body_b64'])
    assert hashlib.sha256(raw_body).hexdigest()==receipt['raw_response_sha256']
    assert json.loads(raw_body)==receipt['data']
    assert receipt['response_read_audit']['sdk_object_model']=='deepseek-flash'
    assert stages.stage_proof(cfg,'identity') is not None
    assert cfg['paid_api_enabled'] is False and cfg['generation_calibrations']=={}
    with pytest.raises(spending.SpendingBlocked,match='already passed'):probe.run(d)
    assert len(seen)==1


@pytest.mark.parametrize('stage',['structure','review'])
def test_cannot_jump_directly_to_complex_judge_task(tmp_path,monkeypatch,stage):
    configured(tmp_path,monkeypatch)
    with pytest.raises(spending.SpendingBlocked,match='requires passed'):stages.build_plan(stage)


def test_identity_then_small_json_is_enforced_and_not_full_acceptance(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);seen=transport(monkeypatch)
    probe.run(approved(tmp_path,cfg,'identity'))
    result=probe.run(approved(tmp_path,cfg,'structure'))
    assert len(seen)==2 and not result['purpose_acceptance_created']
    assert stages.stage_proof(cfg,'structure') is not None


def test_mismatched_model_and_length_never_create_stage_evidence(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);seen=transport(monkeypatch,wrong=True)
    result=probe.run(approved(tmp_path,cfg,'identity'))
    assert len(seen)==1 and result['rows'][0]['error_kind']=='ValueError'
    assert result['rows'][0]['requested_model']=='deepseek-flash'
    assert result['rows'][0]['response_model']=='glm-5.3'
    assert result['rows'][0]['model_identity_matches'] is False
    assert stages.stage_proof(cfg,'identity') is None
    with pytest.raises(spending.SpendingBlocked):stages.build_plan('structure')


def test_stage_proof_cannot_survive_key_change_or_response_tampering(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);transport(monkeypatch)
    d=approved(tmp_path,cfg,'identity');probe.run(d)
    monkeypatch.setattr(stages,'credential_binding',lambda *args:{'fixture':'different_key'})
    with pytest.raises(spending.SpendingBlocked):stages.build_plan('structure')
    monkeypatch.setattr(stages,'credential_binding',lambda *args:{'fixture':'key_revision'})
    next(d.glob('*_response.json')).write_text('{}')
    with pytest.raises(spending.SpendingBlocked):stages.build_plan('structure')


def test_ordinary_judge_cannot_skip_staged_validation(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch,generation_calibration_required=True)
    monkeypatch.setattr(stages,'stage_proof',lambda *args:None)
    with pytest.raises(spending.SpendingBlocked,match='representative review stage'):
        spending.reserve(MODELS['judge'],[],{'max_tokens':2048},purpose='judge')
    assert not (tmp_path/'ledger.sqlite').exists()


def test_new_response_diagnostics_do_not_save_echoed_credential(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);d=approved(tmp_path,cfg,'identity')
    secret='synthetic-stage-secret';real=httpx.Client
    def handle(request):
        return httpx.Response(200,request=request,json={'id':secret,'model':secret,
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':secret}}]})
    monkeypatch.setattr(probe,'Client',lambda **kw:real(**{**kw,'transport':httpx.MockTransport(handle)}))
    monkeypatch.setattr(probe,'credential',lambda *args:secret)
    result=probe.run(d)
    assert result['rows'][0]['response_model']=='[REDACTED_KEY]'
    receipt=json.loads(next(d.glob('*_response.json')).read_text())
    assert receipt['original_response_text'] is None and receipt['original_response_body_b64'] is None
    assert receipt['response_read_audit']['sdk_object_model']=='[REDACTED_KEY]'
    for p in d.glob('*.json'):assert secret not in p.read_text()


def test_financial_halt_cannot_be_recorded_as_stage_pass(tmp_path,monkeypatch):
    cfg=configured(tmp_path,monkeypatch);d=approved(tmp_path,cfg,'identity');seen=transport(monkeypatch)
    original=probe.settle
    def halt(*args,**kwargs):
        original(*args,**kwargs)
        return {'halt_reason':'synthetic_financial_halt'}
    monkeypatch.setattr(probe,'settle',halt)
    result=probe.run(d)
    assert result['stopped_on_error'] and len(seen)==1
    assert not list(Path(cfg['receipt_directory']).glob('*_judge_stage_passed.json'))
