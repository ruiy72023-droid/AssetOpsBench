"""Versioned 800-character reason policy over unchanged v3 semantic checks."""
import copy,hashlib,json
from pathlib import Path
from jsonschema import validate as schema_validate
from . import judge_review_response_contract as v3,judge_review_protocol as base
POLICY_ID='industrial_finish_reason_policy_v4_800'
MAX_REASON_CHARS=800


def descriptor():
    return {'id':POLICY_ID,'max_reason_chars':MAX_REASON_CHARS,
        'implementation_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'response_contract':v3.descriptor()}


def bind(packet):
    v3.validate_packet(packet);bound=copy.deepcopy(packet);bound['reason_policy']=descriptor()
    bound['packet_sha256']=base.digest({k:v for k,v in bound.items() if k!='packet_sha256'})
    return bound


def validate_packet(packet):
    v3.validate_packet(packet)
    if packet.get('reason_policy')!=descriptor():raise base.EvidenceIntegrityError('reason policy changed')


def validate_historical(packet,value):
    """Re-evaluate original v3 content under v4 rules without rewriting evidence."""
    v3.validate_packet(packet);schema=v3.response_schema(packet);schema['properties']['reason']['maxLength']=MAX_REASON_CHARS
    schema_validate(value,schema)
    diagnostic=copy.deepcopy(value);diagnostic['reason']='Length is checked against policy v4; this copy checks all remaining v3 rules.'
    v3.validate_judgment(packet,diagnostic)
    return value


def validate_judgment(packet,value):
    validate_packet(packet);return validate_historical(packet,value)


def render_request(packet):
    validate_packet(packet);request=v3.render_request(packet);body=request['body'];system=body['messages'][0]['content']
    if system.count('"maxLength": 400')!=1:raise base.EvidenceIntegrityError('unexpected prior reason schema')
    body['messages'][0]['content']=system.replace('"maxLength": 400','"maxLength": 800')
    from .api_sizing import input_bytes
    measured=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
    return {'body':body,'body_sha256':base.digest(body),'input_reserved_bytes':measured,
        'status':'prepared_offline' if measured<=64000 else 'isolated_oversized','paid_calls':0,
        'reason_policy':descriptor(),'remote_validated':False}
