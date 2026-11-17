"""Opt-in visible starting parameter values; never reveals the recovery profile."""
def validate_initial_parameters(spec):
    if not isinstance(spec,dict) or set(spec)!={'version','temperature_setpoint'} or spec['version']!='normal_visible_initial_parameters_v1':
        raise ValueError('unsupported normal initial parameter contract')
    value=spec['temperature_setpoint']
    if type(value) not in {int,float} or not 5<=value<=15:
        raise ValueError('initial temperature_setpoint outside public limits')
    return {'temperature_setpoint':float(value)}
