"""Opt-in synthetic feedback mechanisms; never claims about OEM equipment.

Old scenarios without recovery_profile retain their exact original behavior.
The profile itself is private; models observe inspections and measured feedback.
"""
PROFILES={'cleanable_fouling','setpoint_only','combined_fouling_and_setpoint','persistent_obstruction','persistent_low_supply','partial_cleaning'}

def validate(profile):
    if not isinstance(profile,dict) or profile.get('version')!='synthetic_recovery_profiles_v1' or profile.get('kind') not in PROFILES:
        raise ValueError('unsupported explicit recovery profile')
    if set(profile)-{'version','kind','target_setpoint'}:raise ValueError('unknown recovery profile field')
    if profile['kind'] in {'setpoint_only','combined_fouling_and_setpoint'}:
        value=profile.get('target_setpoint')
        if type(value) not in {float,int} or not 5<=value<=15:raise ValueError('synthetic target setpoint out of range')
    elif 'target_setpoint' in profile:raise ValueError('irrelevant hidden setpoint')
    return profile

def flow_for(profile,doc):
    p=validate(profile);kind=p['kind'];records=doc['industrial_operations'].values()
    cleaned=any(r['action']=='sim_maintenance' and r['execution_status']=='applied' for r in records)
    setpoint_ok=doc['parameters'].get('temperature_setpoint')==p.get('target_setpoint')
    if kind=='cleanable_fouling':flow=100. if cleaned else 20.
    elif kind=='setpoint_only':flow=100. if setpoint_ok else 20.
    elif kind=='combined_fouling_and_setpoint':flow=100. if cleaned and setpoint_ok else (55. if cleaned or setpoint_ok else 20.)
    elif kind=='persistent_obstruction':flow=20.
    elif kind=='persistent_low_supply':flow=35.
    else:flow=65. if cleaned else 20.
    return flow if doc['operating_mode']=='RUNNING' else 0.

def required_remedy_actions(profile):
    kind=validate(profile)['kind']
    if kind=='setpoint_only':return {'sim_set_parameter','sim_start'}
    if kind=='combined_fouling_and_setpoint':return {'sim_maintenance','sim_set_parameter','sim_start'}
    return {'sim_maintenance','sim_start'}

PUBLIC_EXTENSION={
    'version':'synthetic_recovery_profiles_v1','synthetic':True,
    'rules':'This opt-in project simulation supports cleaning-responsive, parameter-responsive, combined, persistent and partial response mechanisms. The active hidden mechanism and target are never disclosed by this contract. Infer effects only from inspection receipts and current feedback. Cleaning or a setpoint change does not by itself certify recovery.',
    'setpoint_authorization':'A parameter target must come from the public task goal and exact user-approved plan; never infer a hidden target.',
    'recovery_verification':'Unchanged: three distinct valid RUNNING feedback timestamps, each 80..120 synthetic_flow_units; otherwise no recovery claim or workorder closure.',
    'completion_evidence':'Only for this opt-in extension: parameter-responsive recovery requires verified parameter-change/start operations; combined recovery also requires verified cleaning. Other recovery mechanisms require verified cleaning/start. All require the unchanged measured feedback window, task-correlated operation receipts and exact approvals.',
    'not_oem_rules':True}


def extend_public_contract(base):
    """Publish one consistent opt-in contract without revealing the active profile."""
    import copy
    contract=copy.deepcopy(base)
    contract.update(version='rule_chiller_v1_public_contract_recovery_profiles_1',
        close_requires='Verified task-correlated remedy/start operations as defined by recovery_extension.completion_evidence, current feedback certificate, INPRG and exact user approval.',
        recovery_extension=copy.deepcopy(PUBLIC_EXTENSION))
    return contract
