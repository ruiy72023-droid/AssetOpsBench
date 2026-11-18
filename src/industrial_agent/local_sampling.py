"""Explicit inference-only sampling; no inherited model-generation defaults."""
import math

VERSION = 'explicit_local_sampling_v1_20261118'

def generation_options(request):
    def number(name, default, low, high=None, inclusive_low=True):
        value = request.get(name, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError('invalid sampling value: ' + name)
        if value < low or (not inclusive_low and value == low) or (high is not None and value > high):
            raise ValueError('invalid sampling range: ' + name)
        return value
    temperature = number('temperature', 0, 0)
    top_p = number('top_p', 1, 0, 1, False)
    min_p = number('min_p', 0, 0, 1)
    penalty = number('repetition_penalty', 1, 0, None, False)
    top_k = request.get('top_k', 0)
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
        raise ValueError('top_k must be a nonnegative integer')
    seed = request.get('seed')
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**63):
        raise ValueError('seed must be an integer in [0, 2**63)')
    if request.get('return_action_logprobs') and (temperature != 1 or top_p != 1 or top_k != 0 or min_p != 0 or penalty != 1):
        raise ValueError('policy_logprobs_require_unwarped_temperature_one')
    if temperature == 0 and (top_p != 1 or top_k != 0 or min_p != 0 or penalty != 1):
        raise ValueError('greedy mode cannot silently ignore sampling controls')
    if temperature == 0:
        return {'do_sample': False, 'temperature': None, 'top_p': None, 'top_k': None,
                'min_p': None, 'repetition_penalty': 1.0}
    return {'do_sample': True, 'temperature': float(temperature), 'top_p': float(top_p),
            'top_k': top_k, 'min_p': float(min_p), 'repetition_penalty': float(penalty)}
