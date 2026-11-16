import copy,json
import pytest
from industrial_agent import judge_context_codec_v1 as c,judge_nonfinish_protocol_v4 as p

def test_four_complete_packets_roundtrip_and_under_cap():
 for i in (803,984,1171,1200):
  req=json.load(open(f'artifacts/industrial/nonfinish_v3_remaining_20261109/prepared_nonfinish_v4/row_{i}/request.json'));body,n=c.encode_body(req['body']);original=json.loads(req['body']['messages'][1]['content']);restored=c.decode(json.loads(body['messages'][1]['content']));assert restored==original and p.allowed_refs(restored)==p.allowed_refs(original) and n<=64000

@pytest.mark.parametrize('kind',['schema_index','schema_size','duplicate_key','string_index','wrapper','invalid_tag'])
def test_corruption_rejected(kind):
 w=c.encode({'doc':{'id':'hello'},'items':[1,2]})
 if kind=='schema_index':w['root'][0]=10000
 if kind=='schema_size':w['root'].append(17)
 if kind=='duplicate_key':w['schemas'][0]=['same','same']
 if kind=='string_index':w['root']=['s',100]
 if kind=='wrapper':w['extra']=1
 if kind=='invalid_tag':w['root']=['bad']
 with pytest.raises(ValueError):c.decode(w)

def test_reserved_strings_and_literal_lists_roundtrip():
 x={'$':'s','root':['s',1,False,None,[],{},-1],'dup':'reference '*20,'duplicate':'reference '*20};assert c.decode(c.encode(x))==x
