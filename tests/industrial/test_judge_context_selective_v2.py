import copy,json
import pytest
from industrial_agent import judge_context_selective_v2 as c,judge_nonfinish_protocol_v4 as p

def test_four_roundtrip_preserves_plain_critical_fields():
 for i in (803,984,1171,1200):
  req=json.load(open(f'artifacts/industrial/nonfinish_v3_remaining_20261109/prepared_nonfinish_v4/row_{i}/request.json'));orig=json.loads(req['body']['messages'][1]['content']);body,n=c.encode_body(req['body']);enc=json.loads(body['messages'][1]['content']);state=enc['original_actor_visible_state'];assert all(state.get(k)==orig['original_actor_visible_state'].get(k) for k in ('approval','plan_approval','approved_plan','proposal','permissions','business_versions','approval_options','plan_progress'));restored=c.decode_packet(enc);assert restored==orig and p.allowed_refs(restored)==p.allowed_refs(orig) and n<=64000

def test_reserved_marker_fails_closed():
 x={'original_actor_visible_state':{c.MARKER:'literal'}}
 with pytest.raises(ValueError):c.encode_packet(x)

def test_injected_duplicate_field_fails_closed():
 x={'original_actor_visible_state':{'evidence':{'a':1},'goal':'x'}};v=c.encode_packet(x);v['original_actor_visible_state']['evidence']={'fake':1}
 with pytest.raises(ValueError):c.decode_packet(v)
