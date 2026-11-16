import json,copy,pytest
from industrial_agent import judge_delegate_metadata_v1 as m

def test_compaction_preserves_body_and_material():
 for i in (803,984,1171):
  q=json.load(open(f'artifacts/industrial/remaining_oversized_delegate_20261109/row_{i}/request.json'));body,n=m.compact(q['body']);restored=m.restore(body);expected=copy.deepcopy(q['body']);restored['messages'][1]['content']=json.loads(restored['messages'][1]['content']);expected['messages'][1]['content']=json.loads(expected['messages'][1]['content']);assert restored==expected;assert (n<=64000)==(i in (803,1171))

def test_reject_broken_version_alias():
 q=json.load(open('artifacts/industrial/remaining_oversized_delegate_20261109/row_803/request.json'));body,_=m.compact(q['body']);p=json.loads(body['messages'][1]['content']);p[m.MARK]['source_version_equals_content_hash_ids'].append('not_a_real_id');body['messages'][1]['content']=json.dumps(p,ensure_ascii=False,separators=(',',':'))
 with pytest.raises(ValueError):m.restore(body)
