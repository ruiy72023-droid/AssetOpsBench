import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('quota_lane',ROOT/'scripts/industrial/expansion_quota_review_20261116.py')
lane=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lane)

def rows():
    return [{'reservation_id':'good','actual':7,'status':'http_200','usage_json':'{"total_tokens":7}'},
            {'reservation_id':lane.RID,'actual':None,'status':'http_429','usage_json':'null'}]

def test_known_episode_review_preserves_unrelated_unknown_receipt():
    data=rows();known,unknown=lane.partition_usage(data)
    assert known[0]['actual']==7 and unknown[0]['actual'] is None
    assert data[1]['status']=='http_429' and len(data)==2

@pytest.mark.parametrize('field,value',[('reservation_id','other'),('status','http_500'),('usage_json','{"total_tokens":0}')])
def test_any_other_unknown_or_conflicting_evidence_blocks(field,value):
    data=rows();data[1][field]=value
    with pytest.raises(ValueError):lane.partition_usage(data)

def test_inconsistent_successful_receipt_blocks():
    data=rows();data[0]['actual']=8
    with pytest.raises(ValueError):lane.partition_usage(data)

def test_repeated_reservation_blocks():
    data=rows();data.append(dict(data[0]))
    with pytest.raises(ValueError):lane.partition_usage(data)

def test_teacher_execution_is_disabled_even_inside_review_lane(monkeypatch):
    import contextlib
    @contextlib.contextmanager
    def observer():yield
    monkeypatch.setattr(lane.durable_entry,'installed_observer',observer)
    original=lane.campaign.execute
    with lane.review_lane():
        with pytest.raises(RuntimeError):lane.campaign.execute(5)
        with pytest.raises(RuntimeError):lane.campaign.pilot.execute(Path('/tmp'))
    assert lane.campaign.execute is original
