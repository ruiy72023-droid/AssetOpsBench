"""Offline-only audit of a proposed reason-length allowance; never accepts a sample."""
import copy
from jsonschema import validate as schema_validate
from . import judge_review_response_contract as contract


def audit(packet,value,proposed_max_chars=800):
    """Preserve the original response; test all other v3 checks on a diagnostic copy.

    This is not a revised production contract or a financial/semantic acceptance.
    """
    result={'strict_v3_valid':False,'reason_length':len(value.get('reason','')) if isinstance(value.get('reason'),str) else None,
        'proposed_max_chars':proposed_max_chars,'extended_shape_and_other_checks_valid':False,
        'original_response_modified':False,'sample_accepted':False,'production_protocol_changed':False}
    try:contract.validate_judgment(packet,value);result['strict_v3_valid']=True
    except Exception as error:result['strict_error_kind']=type(error).__name__
    try:
        if type(proposed_max_chars) is not int or not 400<=proposed_max_chars<=800:raise ValueError('invalid offline audit bound')
        schema=contract.response_schema(packet);schema['properties']['reason']['maxLength']=proposed_max_chars
        schema_validate(value,schema)
        diagnostic=copy.deepcopy(value);diagnostic['reason']='Offline diagnostic placeholder; original response is unchanged.'
        contract.validate_judgment(packet,diagnostic)
        result['extended_shape_and_other_checks_valid']=True
    except Exception as error:result['extended_error_kind']=type(error).__name__
    return result
