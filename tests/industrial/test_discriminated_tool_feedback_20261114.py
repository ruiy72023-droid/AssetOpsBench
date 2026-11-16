"""Explain actual action-specific errors without repairing invalid arguments."""
import copy

import pytest
from jsonschema import ValidationError, validate

from industrial_agent.decision_contract import compact_error
from industrial_agent.runtime import TOOLS


def schema():
    return next(t['function']['parameters'] for t in TOOLS['workorder']
                if t['function']['name']=='propose_workorder')


def test_create_string_null_rejected_with_relevant_type_feedback():
    args={'action':'create_workorder','arguments':{'site_id':'MAIN','description':'Maintenance'},'target_id':'null'}
    before=copy.deepcopy(args)
    with pytest.raises(ValidationError) as caught:validate(args,schema())
    message=compact_error(caught.value)
    assert 'target_id' in message and 'expected JSON type null' in message
    assert 'Omit the field' in message and 'certificate_id' not in message
    assert args==before
    # The two originally documented forms remain valid; no auto-conversion.
    validate({k:v for k,v in args.items() if k!='target_id'},schema())
    validate({**args,'target_id':None},schema())


def test_create_description_error_does_not_echo_payload_or_other_branches():
    secret='PRIVATE_VALUE_'*20
    with pytest.raises(ValidationError) as caught:
        validate({'action':'create_workorder','arguments':{'site_id':'MAIN','description':secret}},schema())
    message=compact_error(caught.value)
    assert 'arguments.description' in message and 'maximum 100' in message
    assert secret not in message and 'certificate_id' not in message


def test_unknown_action_keeps_generic_schema_failure():
    with pytest.raises(ValidationError) as caught:
        validate({'action':'invented_action','arguments':{}},schema())
    assert 'Use the published tool schema' in compact_error(caught.value)
