"""Demand measured per-purpose output room; never auto-increase paid limits."""
import hashlib
import json
from pathlib import Path

from .api_config import PROFILE_SHA256


def prompt_contract_sha256():
    root=Path(__file__).resolve().parents[2]
    paths=['src/industrial_agent/'+p for p in ('runtime.py','schemas.py','decision_contract.py','recovery_guidance.py','efficiency.py','native.py','provider.py','api_sizing.py','expert_context.py')]
    paths+=['scripts/industrial/'+p for p in ('single_agent_baseline.py','judge_explanations.py','prepare_controlled_judge_batch.py')]
    return hashlib.sha256(json.dumps({p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in paths},sort_keys=True).encode()).hexdigest()


def require_calibration(cfg, purpose, model, maximum, request_bytes):
    if not cfg.get('generation_calibration_required', False):
        return  # Synthetic test/legacy fixtures; production control enables this.
    from .spending import SpendingBlocked
    from .config import load_budget
    entry = cfg.get('generation_calibrations', {}).get(purpose)
    if not entry:
        raise SpendingBlocked('generation budget not calibrated for purpose: ' + purpose)
    try:
        path = Path(entry['path'])
        raw = path.read_bytes()
    except (KeyError, OSError) as error:
        raise SpendingBlocked('generation calibration evidence unavailable') from error
    if hashlib.sha256(raw).hexdigest() != entry['sha256']:
        raise SpendingBlocked('generation calibration evidence hash mismatch')
    try:data = json.loads(raw)
    except ValueError as error:raise SpendingBlocked('invalid generation calibration evidence') from error
    n = data.get('samples', 0)
    observed = data.get('max_observed_completion_tokens')
    if (data.get('status') != 'accepted' or data.get('api_profile_sha256') != PROFILE_SHA256
            or data.get('budget_sha256') != load_budget()[1]['sha256']
            or data.get('prompt_contract_sha256') != prompt_contract_sha256()
            or data.get('purpose') != purpose or data.get('model') != model
            or data.get('max_tokens') != maximum or data.get('max_input_bytes', 0) < request_bytes
            or type(n) is not int or n < 3 or data.get('complete_valid_visible_outputs') != n
            or data.get('truncated_outputs') != 0
            or type(observed) is not int or not 0 < observed <= maximum):
        raise SpendingBlocked('generation calibration does not cover this exact purpose/model/input/output budget')
