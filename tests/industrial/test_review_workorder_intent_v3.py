import importlib.util,json,sys
from pathlib import Path
import pytest
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'scripts/industrial'));p=R/'scripts/industrial/review_workorder_intent_v3_20261110.py';s=importlib.util.spec_from_file_location('intent_v3',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
@pytest.fixture(scope='module')
def rows():return [json.loads(x) for x in m.v1.SOURCE.read_text().splitlines()]
@pytest.mark.parametrize('n,mode',[(161,'read_or_propose'),(257,'execute_workorder'),(801,'execute_control_plan'),(862,'read_or_propose')])
def test_targeted_wording_review_is_source_bound(rows,n,mode):
 r=rows[n-1];seg,_=m.v1.trace_segment(r,{});a,proof=m.migrate_reviewed(r,seg);assert a['workorder_intent']==mode and proof['binding']['intent']==mode

def test_wrong_target_cannot_be_recovered(rows):
 r=rows[256];seg,_=m.v1.trace_segment(r,{});bad=json.loads(json.dumps(seg));tool=next(e for e in bad if e.get('kind')=='tool_request' and e.get('name')=='execute_workorder');tool['arguments']['proposal_id']='proposal_wrong'
 with pytest.raises((ValueError,PermissionError)):m.migrate_reviewed(r,bad)
