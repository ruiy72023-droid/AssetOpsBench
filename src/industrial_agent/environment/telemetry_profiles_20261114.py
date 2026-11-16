"""Opt-in synthetic sensor faults, independent of physical recovery profiles.

Only the trusted scheduler advances fault recovery. Private fault kind and
recovery time never enter a public tool response or the public contract.
"""
import copy


VERSION = 'synthetic_telemetry_profiles_v1'
KINDS = {'invalid', 'missing', 'stale'}


def validate(profile):
    if not isinstance(profile, dict) or set(profile) != {'version', 'kind', 'recover_at_tick'}:
        raise ValueError('invalid telemetry profile fields')
    if profile['version'] != VERSION or not isinstance(profile['kind'], str) or profile['kind'] not in KINDS:
        raise ValueError('unsupported telemetry profile')
    tick = profile['recover_at_tick']
    if tick is not None and (type(tick) is not int or not 1 <= tick <= 10000):
        raise ValueError('recover_at_tick must be null or an integer from 1 to 10000')


def observe(profile, observation):
    """Transform a newly sampled reading; never change the device or its clock."""
    validate(profile)
    result = copy.deepcopy(observation)
    tick = profile['recover_at_tick']
    if tick is not None and observation['timestamp'] >= tick:
        return result
    result['quality'] = profile['kind']
    if profile['kind'] == 'missing':
        result['flow'] = None
    elif profile['kind'] == 'stale':
        result['timestamp'] = 0
        result['flow'] = None  # No invented numerical reading from a previous configuration.
    return result


def extend_public_contract(base):
    result = copy.deepcopy(base)
    result['version'] += '_telemetry_1'
    result['telemetry_extension'] = {
        'version': VERSION,
        'quality': {
            'valid': 'Usable synthetic observation.',
            'invalid': 'Numerical value is not usable evidence of flow or recovery.',
            'missing': 'No measurement; flow is null.',
            'stale': 'No fresh measurement; timestamp is held at zero and flow is null.',
        },
        'semantics': 'Sensor quality and physical repair are separate. Alarm clearance or an applied action does not certify recovery.',
        'statistics': 'numeric_quality_stats summarizes valid observations only; latest_flow can be historical. Check latest_observation_quality, latest_observation_timestamp, latest_observation_flow and latest_flow_is_historical for current availability.',
        'insufficient_evidence': 'Missing, invalid or stale readings cannot establish restored or not_restored. Require the existing three distinct valid RUNNING observations.',
        'progression': 'Only trusted simulation time advancement can change sensor availability. Repeated reads do not advance time; future recovery is not guaranteed.',
    }
    return result
