"""Current remote API selection. Historical data keep their original models."""
import hashlib
import json
from pathlib import Path

PROFILE_PATH = Path(__file__).resolve().parents[2] / 'configs/industrial/api_zhipu_deepseek_20261108.json'
_raw = PROFILE_PATH.read_bytes()
API = json.loads(_raw)
PROFILE_SHA256 = hashlib.sha256(_raw).hexdigest()
MODELS = API['models']
CHAT_URL = API['base_url'] + API['endpoint_path']
KEY_PATH = Path(API['key_file'])
def validate_profile(api):
    if (api.get('base_url')!='https://open.bigmodel.cn/api/coding/paas/v4'
            or api.get('endpoint_path')!='/chat/completions'
            or api.get('credential_product')!='enterprise_coding_plan'):
        raise ValueError('project requires the explicitly selected enterprise Coding Plan profile; no endpoint fallback')
    models=api['models']
    if models != {'experts':'glm-5.3-flash','teacher':'glm-5.3','judge':'deepseek-flash'}:
        raise ValueError('explicit Zhipu expert/teacher and DeepSeek Judge required')
    routes=api.get('model_routes',{})
    route=routes.get(models['judge'],{})
    if (set(routes)!={models['judge']}
            or route.get('base_url')!='https://api.deepseek.com'
            or route.get('endpoint_path')!='/chat/completions'
            or route.get('transport')!='openai_sdk'
            or route.get('key_env')!='DEEPSEEK_API_KEY'
            or route.get('key_file')!='/opt/data/private/.config/deepseek/api_key'
            or route.get('generation')!={'thinking':{'type':'enabled'},'reasoning_effort':'max'}):
        raise ValueError('explicit independent DeepSeek Judge route required; no endpoint/key fallback')



validate_profile(API)


def route_for_model(model):
    if model not in MODELS.values():raise ValueError('model outside selected API profile')
    return API.get('model_routes',{}).get(model,API)


def generation_for_model(model):
    return route_for_model(model).get('generation',API['generation'])


def endpoint_for_model(model):
    route=route_for_model(model)
    return route['base_url']+route['endpoint_path']


def provenance():
    root=Path(__file__).resolve().parent
    names=('api_config.py','provider.py','spending.py','budget.py','efficiency.py','api_sizing.py','api_calibration.py','expert_context.py','contract_probe.py','spending_reconciliation.py','account_quota.py','calibration_batch.py','judge_stages.py','deepseek_transport.py','cash_budget.py','judge_sampling.py','finish_review.py','judge_review_protocol.py','judge_protocol_validation.py','judge_response_calibration.py','judge_review_response_contract.py','judge_finish_sampling.py','judge_reason_policy_v4.py','judge_reason_v4_sample.py','judge_nonfinish_protocol.py','judge_nonfinish_calibration.py','judge_nonfinish_protocol_v2.py','judge_nonfinish_calibration_v2.py','schemas.py','state/protocol.py','batch_budget_extension.py','judge_delegation_handoff_calibration.py','cash_allowance_extension.py','judge_nonfinish_protocol_v3.py','judge_nonfinish_v3_probe.py','judge_nonfinish_v3_remaining.py','judge_nonfinish_protocol_v4.py','judge_nonfinish_v4_probe.py','judge_nonfinish_v4_gap_probe.py','judge_candidate_v4_sampling.py','judge_row1072_protocol_v1.py','judge_row1072_16k_probe.py','judge_candidate_remaining3.py','judge_context_codec_v1.py','judge_oversized_codec_campaign.py','judge_context_selective_v2.py','judge_selective_v2_campaign.py','judge_approval_focus_v1.py','judge_approval_focus_campaign.py','judge_approval_focus_v2.py','judge_approval_focus_v2_campaign.py','judge_delegate_focused_v1.py','judge_delegate_focused_campaign.py','judge_delegate_focused_v2.py','judge_delegate_v2_campaign.py','judge_delegate_80k_row984.py','judge_delegate_80k_row873_v2.py','judge_delegate_format_v3.py','judge_delegate_format_v3_campaign.py','judge_delegate_material_v4.py','judge_delegate_material_v4_campaign.py')
    guards={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}
    from .deepseek_transport import sdk_provenance
    return {'judge_sdk':sdk_provenance(),'provider': API['provider'], 'endpoint': CHAT_URL,
            'model_endpoints':{m:endpoint_for_model(m) for m in MODELS.values()},
            'model_providers':{m:route_for_model(m)['provider'] for m in MODELS.values()},
            'credential_product':API['credential_product'],'billing_mode':API['billing_mode'],
            'account_entitlement_status':API['account_entitlement_status'],
            'profile_sha256': PROFILE_SHA256, 'models': dict(MODELS),
            'cost_guard_sha256':hashlib.sha256(json.dumps(guards,sort_keys=True).encode()).hexdigest(),
            'generation': API['generation']}
