import importlib.util
import json
from pathlib import Path
import time

import pytest

spec=importlib.util.spec_from_file_location('final_eval',Path(__file__).resolve().parents[2]/'scripts/industrial/evaluate_4b_final_protocol_20261116.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def readiness(tmp_path,n=17,stop=False):
    result={'all17_have_actual_dispositions':n==17,'results':[{'stop_reasons':['provider_error'] if stop and i==0 else [],'score':{'success':False}} for i in range(n)]}
    report=tmp_path/'measurement.json';report.write_text(json.dumps(result))
    ready=tmp_path/'ready.json';ready.write_text(json.dumps({'status':'ready_for_original_dev42_with_disclosed_limits','measurement_report':str(report),'files':{str(report):m.sha(report)}}))
    return ready,report


def test_all_quality_failures_are_valid_measured_results(tmp_path):
    ready,_=readiness(tmp_path)
    _,measurement=m.require_actual_measurement(ready)
    assert len(measurement['results'])==17
    assert not any(r['score']['success'] for r in measurement['results'])


@pytest.mark.parametrize('kind',['known','transport','wrong_model','wrong_cap','unknown_usage'])
def test_local_output_cap_requires_raw_identity_and_exact_budget(tmp_path,kind):
    model='Qwen3-4B:base'
    failure={'role':'coordinator','request':1,'error_kind':'IncompleteResponseError'}
    if kind=='transport':failure['error_kind']='ReadTimeout'
    data={'model':model if kind!='wrong_model' else 'other',
          'choices':[{'finish_reason':'length'}],
          'usage':{'prompt_tokens':4,'completion_tokens':8 if kind!='wrong_cap' else 7,'total_tokens':12}}
    events=[{'kind':'local_request','request':1,'payload':{'max_tokens':8}},
            {'kind':'local_raw_response','request':1,'data':data}]
    (tmp_path/'coordinator.local.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in events))
    score={'success':False,'checks':{'allowed_terminal':False},'budget':{'unknown_usage_calls':int(kind=='unknown_usage')}}
    disposition=m.evaluation_disposition(tmp_path,None,[failure],score,0,model)
    assert bool(disposition['stop_reasons'])==(kind!='known')
    if kind=='known':assert disposition['known_output_length_quality_failure']


@pytest.mark.parametrize('n,stop',[(16,False),(17,True)])
def test_incomplete_or_provider_stopped_measurement_cannot_start_base(tmp_path,n,stop):
    ready,_=readiness(tmp_path,n,stop)
    with pytest.raises(ValueError):m.require_actual_measurement(ready)


def test_modified_measurement_cannot_start_base(tmp_path):
    ready,report=readiness(tmp_path);report.write_text('{}')
    with pytest.raises(AssertionError):m.require_actual_measurement(ready)


def test_scope_grant_cannot_move_between_models_operations_or_endpoints(tmp_path):
    plan={'operation_id':'dev42'};scope={'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions','models':['glm-5.3-flash']}
    (tmp_path/'plan.json').write_text(json.dumps(plan));(tmp_path/'egress_scope_NOT_AUTHORIZED.json').write_text(json.dumps(scope))
    grant={'approved':True,'operation_id':'dev42','plan_sha256':m.sha(tmp_path/'plan.json'),'scope_sha256':m.sha(tmp_path/'egress_scope_NOT_AUTHORIZED.json'),**scope,'explicit_user_reply':'specific approval','expires_unix':time.time()+60}
    path=tmp_path/'grant.json'
    for delta in [{'operation_id':'test42'},{'models':['another-model']},{'endpoint':'https://another.example'},{'expires_unix':time.time()-1}]:
        path.write_text(json.dumps({**grant,**delta}))
        with pytest.raises(AssertionError):m.require_grant(tmp_path,path)
    path.write_text(json.dumps(grant));assert m.require_grant(tmp_path,path)==plan


@pytest.fixture
def evaluation_inputs(tmp_path,monkeypatch):
    repo=tmp_path/'repo';repo.mkdir();monkeypatch.setattr(m,'ROOT',repo)
    control=tmp_path/'control.json';control.write_text(json.dumps({'paid_api_enabled':False,'batch_id':'test_only'}));monkeypatch.setattr(m,'CONTROL',control)
    for name in ['serve_local_coordinator.py','local_4b_identity.py']:
        p=repo/'scripts/industrial'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('# fixture only\n')
    dataset=repo/'data/industrial/benchmark_v4';dataset.mkdir(parents=True)
    private=[{'task_id':f'{split}_{i}','split':split,'group':'fixture','scenario':{}} for split in ['train','dev','test'] for i in range(42)]
    public=[{'task_id':r['task_id'],'goal':'Synthetic fixture only.','kind':'diagnose','asset_id':'SIM_FIXTURE','permissions':[]} for r in private]
    for name,rows in [('private.jsonl',private),('public.jsonl',public)]:
        (dataset/name).write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (dataset/'manifest.json').write_text(json.dumps({'hashes':{name:m.sha(dataset/name) for name in ['private.jsonl','public.jsonl']}}))
    budget=repo/'budget.yaml';budget.write_text('generation:\n  coordinator_max_new_tokens: 4096\n  expert_max_new_tokens: 4096\n  summary_max_new_tokens: 1024\n  tool_argument_validation: runtime_bounded_feedback_v1\n')
    profile=repo/'context.json';profile.write_text(json.dumps({'context':49152,'output_reserve':4096,'base_revision':m.REVISION}))
    ready,measurement=readiness(tmp_path)
    cases=[]
    for i in range(17):
        d=tmp_path/('measurement_%02d'%i);d.mkdir();(d/'plan.json').write_text(json.dumps({'budget_path':str(budget),'budget_sha256':m.sha(budget),'max_input_bytes':96000,'max_calls':120,'reservation_limit':2000000}));cases.append({'directory':str(d)})
    (tmp_path/'manifest.json').write_text(json.dumps({'files':{},'cases':cases}))
    monkeypatch.setattr(m.pilot,'source_hashes',lambda:{})
    import freeze_4b_retrieval_inputs_20261113 as retrieval
    monkeypatch.setattr(retrieval,'inputs',lambda:{'files':{},'profile_path':'fixture','models':{},'corpus_sha256':'fixture'})
    return repo,ready,profile


def test_base_adapter_and_final_test_share_one_protocol_and_scoped_experts(evaluation_inputs,tmp_path):
    repo,ready,profile=evaluation_inputs
    base=repo/'base';adapter=repo/'adapter';adapter.mkdir();(adapter/'adapter_model.safetensors').write_bytes(b'FIXTURE_NOT_MODEL_WEIGHTS')
    tuned=repo/'tuned'
    m.prepare(base,ready,context_profile=profile)
    m.prepare(tuned,ready,adapter=adapter,context_profile=profile)
    b=json.loads((base/'plan.json').read_text());s=json.loads((tuned/'plan.json').read_text())
    assert b['evaluation_protocol_sha256']==s['evaluation_protocol_sha256']
    assert b['policy_version']!=s['policy_version'] and b['model_kind']=='untrained_base'
    assert len(b['cases'])==42 and len({c['public']['task_id'] for c in b['cases']})==42
    from operation_fee_waiver_20261114 import request_scope_check
    cfg=json.loads((base/'case_01/pilot_control.json').read_text());plan=json.loads((base/'case_01/plan.json').read_text())
    for role in ['monitoring','knowledge','workorder']:
        request_scope_check(cfg,'glm-5.3-flash',m.pilot.PURPOSE,f"/opt/industrial-runtime/runs/{plan['run_id']}/{role}.api.jsonl",plan['task_scope'],{}, {'plan_sha256':m.pilot.sha(plan)})
    with pytest.raises(Exception,match='model/role/task scope mismatch'):
        request_scope_check(cfg,'glm-5.3-flash',m.pilot.PURPOSE,f"/opt/industrial-runtime/runs/{plan['run_id']}/coordinator.api.jsonl",plan['task_scope'],{}, {'plan_sha256':m.pilot.sha(plan)})
    selection=tmp_path/'selection.json';selection.write_text(json.dumps({'status':'method_frozen_before_test','evaluation_protocol_sha256':b['evaluation_protocol_sha256'],'allowed_test_policy_versions':[b['policy_version']]}))
    target=repo/'test';m.prepare(target,ready,split='test',selection_manifest=selection,context_profile=profile)
    t=json.loads((target/'plan.json').read_text());assert t['evaluation_protocol_sha256']==b['evaluation_protocol_sha256']
    assert not {c['public']['task_id'] for c in b['cases']}&{c['public']['task_id'] for c in t['cases']}
