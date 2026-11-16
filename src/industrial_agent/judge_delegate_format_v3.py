"""Offline, versioned prompt clarification; does not authorize or send requests."""
import copy,json
from . import judge_delegate_focused_v1 as focus
from .api_sizing import input_bytes
VERSION='industrial_delegate_focus_format_v3'
CLARIFICATION=(' FORMAT RULE: The schema above describes the response; it is not the response. '
 'Return exactly these seven top-level keys: protocol_id, row, action, verdict, conditions, evidence_refs, reason. '
 'Never include type, properties, required, additionalProperties, response_format, or any other extra top-level key. '
 'The API response_format is a transport setting, not an output field. Return only the JSON object.')
def render(packet,unexpanded):
    body,_=focus.render(packet,unexpanded);body=copy.deepcopy(body);body['messages'][0]['content']+=CLARIFICATION
    return body,input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
def validate(packet,body,message,material):
    if not body['messages'][0]['content'].endswith(CLARIFICATION):raise ValueError('format v3 prompt missing')
    return focus.validate(packet,body,message,material)
