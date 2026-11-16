import json

import httpx
import pytest

from industrial_agent import provider
from industrial_agent.api_config import CHAT_URL, MODELS, API, PROFILE_PATH, validate_profile, provenance, endpoint_for_model


def test_old_queue_model_is_rejected_before_creating_trace(tmp_path):
    for old in ('Qwen3.8-Flash', 'DeepSeek-V4-Pro-0813', 'GLM-5.3'):
        with pytest.raises(ValueError, match='old paid queues'):
            provider.Provider(old, tmp_path / 'old.jsonl')
    assert not (tmp_path / 'old.jsonl').exists()


def test_old_environment_key_is_not_a_fallback(tmp_path, monkeypatch):
    path = tmp_path / 'key'
    path.touch(mode=0o600)
    monkeypatch.setattr(provider, 'KEY_PATH', path)
    monkeypatch.delenv('ZHIPU_API_KEY', raising=False)
    monkeypatch.setenv('PARATERA_API_KEY', 'old-secret-never-use')
    with pytest.raises(ValueError, match='empty'):
        provider.credential()
    path.write_text('synthetic-new-key\n')
    assert provider.credential() == 'synthetic-new-key'
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        provider.credential()


@pytest.mark.parametrize('model_role',['experts','teacher','judge'])
def test_zhipu_transport_preserves_reasoning_and_accounts_usage(tmp_path, monkeypatch,model_role):
    config = tmp_path / 'control.json'
    config.write_text(json.dumps({
        'paid_api_enabled': True, 'batch_id': 'synthetic', 'batch_token_limit': 100000,
        'max_calls': 2, 'max_input_bytes': 64000, 'max_output_tokens': 2048,
        'allowed_models': list(MODELS.values()),
        'total_output_limit_validated_models': list(MODELS.values()),
        'ledger_path': str(tmp_path / 'ledger.sqlite'), 'receipt_directory': str(tmp_path / 'receipts')}))
    monkeypatch.setenv('INDUSTRIAL_API_SPENDING_CONTROL', str(config))
    monkeypatch.setattr(provider, 'credential', lambda *args: 'synthetic-key')
    seen = []

    def handle(request):
        assert str(request.url) == endpoint_for_model(MODELS[model_role])
        assert str(request.url) == ('https://api.deepseek.com/chat/completions' if model_role=='judge' else 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions')
        assert request.headers['Authorization'] == 'Bearer synthetic-key'
        body = json.loads(request.content)
        seen.append(body)
        assert body['model'] == MODELS[model_role]
        assert body['max_tokens'] == 512
        assert body['thinking'] == {'type': 'enabled'}
        assert body['reasoning_effort'] == API['generation']['reasoning_effort']
        assert body['messages'][0]['reasoning_content'] == 'synthetic retained reasoning'
        return httpx.Response(200, request=request, json={
            'model': MODELS[model_role],
            'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'OK'}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 30, 'total_tokens': 40}})

    real_client = httpx.Client
    monkeypatch.setattr(provider, 'Client', lambda **kw: real_client(
        **{**kw, 'transport': httpx.MockTransport(handle)}))
    p = provider.Provider(MODELS[model_role], tmp_path / 'trace.jsonl', max_tokens=512)
    message, usage = p.chat([{'role': 'assistant', 'content': 'earlier',
                             'reasoning_content': 'synthetic retained reasoning'}])
    assert message['content'] == 'OK' and usage['total_tokens'] == 40
    assert len(seen) == 1
    assert 'synthetic-key' not in p.trace.read_text()


def test_enterprise_profile_is_versioned_without_rewriting_historical_standard_profile():
    from industrial_agent.audit import ROOT
    assert PROFILE_PATH.name=='api_zhipu_deepseek_20261108.json'
    assert API['credential_product']=='enterprise_coding_plan'
    old=json.loads((ROOT/'configs/industrial/api_zhipu_20261107.json').read_text())
    assert old['base_url']=='https://open.bigmodel.cn/api/paas/v4'
    assert old['models']['judge']=='glm-5.2' and MODELS['judge']=='deepseek-flash'
    assert all(old['models'][r]==MODELS[r] for r in ('experts','teacher'))
    assert old['generation']==API['generation']
    assert provenance()['credential_product']=='enterprise_coding_plan'
    assert provenance()['account_entitlement_status']=='user_confirmed; not verified by new network calls'
    with pytest.raises(ValueError,match='enterprise Coding Plan'):validate_profile(old)
    for name in ('continuation_pipeline.json','continuation_pipeline_v34.json','dual_pipeline_comparison.json','h1_runtime_release.json'):
        data=json.loads((ROOT/'configs/industrial'/name).read_text())
        assert (data.get('api_profile') or data.get('current_api_profile'))=='configs/industrial/'+PROFILE_PATH.name


@pytest.mark.parametrize('change',[
    {'base_url':'https://open.bigmodel.cn/api/paas/v4'},
    {'base_url':'https://example.invalid/api/coding/paas/v4'},
    {'credential_product':'standard_api'},
    {'endpoint_path':'/other'}])
def test_enterprise_profile_cannot_silently_fall_back_or_change_product(change):
    with pytest.raises(ValueError,match='no endpoint fallback'):validate_profile({**API,**change})


@pytest.mark.parametrize('options', [
    {'thinking': {'type': 'disabled'}}, {'reasoning_effort': 'none'},
    {'tool_choice': 'none'}, {'stream': True}])
def test_unreviewed_zhipu_protocol_override_is_blocked(tmp_path, monkeypatch, options):
    monkeypatch.setattr(provider, 'credential', lambda *args: pytest.fail('must reject before credential access'))
    p = provider.Provider(MODELS['judge'], tmp_path / 'trace.jsonl')
    with pytest.raises(ValueError):
        p.chat([{'role': 'user', 'content': 'public'}], **options)


def test_generous_budget_cannot_be_reenabled_by_environment(monkeypatch):
    from industrial_agent.config import load_budget
    from industrial_agent.audit import ROOT
    monkeypatch.setenv('INDUSTRIAL_BUDGET_PROFILE', str(ROOT / 'configs/industrial/generous.example.yaml'))
    with pytest.raises(ValueError, match='current user cost policy'):
        load_budget()


def test_archived_remote_protocol_cannot_bypass_current_provider(tmp_path, monkeypatch):
    from industrial_agent.audit import ROOT
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/industrial'))
    from frozen_resume import prepare
    (tmp_path / 'protocol.json').write_text(json.dumps({'coordinator': 'DeepSeek-V4-Pro-0813'}))
    with pytest.raises(ValueError, match='old remote API protocol retired'):
        prepare(tmp_path, tmp_path / 'unpack')
    assert not (tmp_path / 'unpack').exists()


@pytest.mark.parametrize('corrupt_mapping', [False, True])
def test_candidate_jobs_validate_original_and_candidate_row_mapping(tmp_path, monkeypatch, corrupt_mapping):
    import hashlib
    import sys
    from industrial_agent.audit import ROOT
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/industrial'))
    from prepare_controlled_judge_batch import main
    row = {'split': 'train', 'sample_hash': 'kept', 'completion': '{}',
           'messages': [{'role': 'user', 'content': '{"state_version":1,"evidence":{},"expert_results":{}}'}]}
    source = tmp_path / 'original.jsonl'
    source.write_text(json.dumps({**row, 'sample_hash': 'excluded'})+'\n'+json.dumps(row)+'\n')
    candidate = tmp_path / 'candidate.jsonl'
    candidate.write_text(json.dumps(row)+'\n')
    old_manifest = tmp_path / 'old.json'
    old_manifest.write_text(json.dumps({'anomaly_cluster_representatives': []}))
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({
        'candidate_data_sha256': hashlib.sha256(candidate.read_bytes()).hexdigest(),
        'source_data_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'source_sampling_manifest': str(old_manifest),
        'samples': [{'source_row_0based': 0 if corrupt_mapping else 1, 'candidate_row_0based': 0,
                     'sample_hash': 'kept', 'requires_new_judge_call': True}]}))
    out = tmp_path / 'jobs'
    monkeypatch.setattr(sys, 'argv', ['prepare', '--data', str(candidate), '--source-data', str(source),
                                    '--manifest', str(manifest), '--output', str(out)])
    if corrupt_mapping:
        with pytest.raises(ValueError, match='mapping mismatch'):
            main()
        assert not out.exists()
    else:
        main()
        job = json.loads((out / 'jobs.jsonl').read_text())
        assert job['row_0based'] == 0 and job['model'] == MODELS['judge']
        assert job['thinking'] == {'type': 'enabled'}
        assert json.loads((out / 'summary.json').read_text())['paid_api_calls'] == 0
