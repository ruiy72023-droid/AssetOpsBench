"""Published project rules, never hidden fixture outcomes or OEM guarantees."""
SIMULATION_CONTRACT={
    'version':'rule_chiller_v1_public_contract_1','synthetic':True,'site_id':'MAIN',
    'alarm_semantics':{'LOW_CONDENSER_FLOW':'Project synthetic condenser-flow alarm; may coexist with RUNNING. No equivalence to an OEM alarm code or interlock is asserted.'},
    'unit_semantics':{'synthetic_flow_units':'Dimensionless project simulation units; no SI conversion or manufacturer limit.'},
    'actions':{'sim_stop':{},'sim_inspect':{'inspection':'condenser'},
        'sim_maintenance':{'procedure':'clean_condenser'},'sim_start':{},
        'sim_set_parameter':{'point':'temperature_setpoint','value':'number from 5 to 15 inclusive; synthetic degC limits'}},
    'action_preconditions':{'sim_stop':'RUNNING','sim_start':'STOPPED',
        'sim_inspect':'STOPPED','sim_maintenance':'STOPPED','sim_set_parameter':'STOPPED'},
    'feedback_verification':{'distinct_simulation_timestamps':3,'unit':'synthetic_flow_units',
        'flow_minimum':80,'flow_maximum':120,'operating_mode':'RUNNING','quality':'valid',
        'advance_time':'coordinator wait_external advances persisted time; read tools do not'},
    'workorder_states':['WAPPR','APPR','INPRG','COMP'],
    'close_requires':'Verified applied maintenance/start, current feedback certificate, INPRG and exact user approval.',
    'manual_use':'Applicable Daikin material supports candidate checks; project procedure and numerical criteria are not manufacturer instructions.',
    'effects':'Maintenance success must be observed. The public contract does not reveal whether any fixture will recover.'}
