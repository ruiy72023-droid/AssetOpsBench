"""Offline-only trial preserving readable decision fields and lossless evidence."""
import copy,json
from . import judge_context_codec_v1 as codec
from .api_sizing import input_bytes
FIELDS=('evidence','expert_results','plan_nodes','hypotheses','operation_details')
MARKER='__encoded_selected_state_fields_v2__'
RULE=('In original_actor_visible_state, the '+MARKER+' object encodes the complete values for named fields. Decode it and merge those fields into original_actor_visible_state before review. All other fields are already plain JSON. '+codec.RULE)

def encode_packet(packet):
    result=copy.deepcopy(packet);s=result['original_actor_visible_state']
    if MARKER in s:raise ValueError('reserved marker collision')
    fields={k:s.pop(k) for k in FIELDS if k in s};s[MARKER]=codec.encode(fields)
    if decode_packet(result)!=packet:raise ValueError('selective codec roundtrip mismatch')
    return result

def decode_packet(packet):
    result=copy.deepcopy(packet);s=result['original_actor_visible_state'];wire=s.pop(MARKER);fields=codec.decode(wire)
    if not isinstance(fields,dict) or any(k not in FIELDS or k in s for k in fields):raise ValueError('invalid selective field set')
    s.update(fields);return result

def encode_body(body):
    out=copy.deepcopy(body);packet=json.loads(out['messages'][1]['content']);enc=encode_packet(packet);out['messages'][0]['content']+='\n'+RULE;out['messages'][1]['content']=json.dumps(enc,ensure_ascii=False,separators=(',',':'));n=input_bytes(out['messages'],{k:v for k,v in out.items() if k!='messages'});return out,n
