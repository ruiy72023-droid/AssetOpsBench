import copy,importlib.util,json,sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'));P=ROOT/'scripts/industrial/review_workorder_intent_v2_20261110.py';spec=importlib.util.spec_from_file_location('review_v2',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
@pytest.fixture(scope='module')
def sample():
 rows=[json.loads(x) for x in m.v1.SOURCE.read_text().splitlines()];r=rows[113];seg,_=m.v1.trace_segment(r,{});return r,seg

def test_known_expert_failure_recovered_without_erasing_evidence(sample):
 row,seg=sample;a,p=m.recovery(row,seg);assert a['workorder_intent']=='execute_workorder';assert p['historical_failure_preserved'] and p['historical_tool_rejections'];assert any(e.get('kind')=='tool_rejected' for e in seg)

def test_rejected_execute_and_missing_result_fail_closed(sample):
 row,seg=sample;bad=copy.deepcopy(seg);e=next(x for x in bad if x.get('kind')=='tool_rejected' and x.get('role')=='workorder');e['name']='execute_workorder'
 with pytest.raises(ValueError):m.recovery(row,bad)
 with pytest.raises(ValueError):m.recovery(row,[e for e in seg if e.get('kind')!='expert_result_accepted'])

def test_unknown_or_network_rejection_never_recovered(sample):
 row,seg=sample;bad=copy.deepcopy(seg);e=next(x for x in bad if x.get('kind')=='tool_rejected' and x.get('role')=='workorder');e['result']['error_kind']='TimeoutError'
 with pytest.raises(ValueError):m.recovery(row,bad)
