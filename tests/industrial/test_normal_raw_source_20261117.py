import importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/industrial'))

def test_raw_completion_index_never_adds_null_defaults_or_changes_teacher_text():
    spec=importlib.util.spec_from_file_location('normal_raw_source',ROOT/'scripts/industrial/source_review_normal_20261117.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    messages=[{'role':'user','content':'{"task_id":"task","state_version":1}'}]
    raw='{"task_id": "task", "state_version": 1, "action": "delegate_monitoring", "instruction": "读取状态"}'
    trace=[{'kind':'coordinator_input','messages':messages,'context_state_version':1},{'kind':'coordinator_output','message':{'content':raw}},{'kind':'action_result'}]
    import hashlib
    identity=hashlib.sha256(json.dumps([messages,raw],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    assert m.trace_samples(trace)=={identity:{'input_index':0,'result_index':2,'context_state_version':1}}
    assert 'null' not in raw
    assert not m.trace_samples(trace[:2]+[{'kind':'action_rejected'}]+trace[2:])
