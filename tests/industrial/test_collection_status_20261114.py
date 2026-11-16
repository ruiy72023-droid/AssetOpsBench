import importlib.util,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('collection_status',ROOT/'scripts/industrial/collection_status_20261114.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def prepare(tmp_path):
    (tmp_path/'process.json').write_text(json.dumps({'pid':123,'script':'runner.py'}))
    (tmp_path/'protocol.json').write_text(json.dumps({'cases':[1,2,3,4]}))
    (tmp_path/'current_status.json').write_text(json.dumps({'checked_unix':100}))


def test_running_process_with_fresh_heartbeat(tmp_path,monkeypatch):
    prepare(tmp_path);monkeypatch.setattr(m,'process_alive',lambda *a:True)
    s=m.inspect(tmp_path,now=105);assert s['health']=='running' and s['running'] and s['total_cases']==4


def test_stale_heartbeat_does_not_claim_healthy_collection(tmp_path,monkeypatch):
    prepare(tmp_path);monkeypatch.setattr(m,'process_alive',lambda *a:True)
    s=m.inspect(tmp_path,now=140);assert s['health']=='monitor_stale' and s['running']


def test_dead_process_is_not_hidden_by_old_running_status(tmp_path,monkeypatch):
    prepare(tmp_path);monkeypatch.setattr(m,'process_alive',lambda *a:False)
    s=m.inspect(tmp_path,now=105);assert s['health']=='stopped' and not s['running']


def test_final_failure_overrides_live_or_stale_process(tmp_path,monkeypatch):
    prepare(tmp_path);monkeypatch.setattr(m,'process_alive',lambda *a:True)
    (tmp_path/'report.json').write_text(json.dumps({'stop':{'case':'case_03'},'results':[{'task_id':'task','score':{'success':False},'summary':{'lifecycle':'BUDGET_EXHAUSTED','budget':{'tokens':578588,'unknown_usage_calls':0},'inflight':0}}]}))
    s=m.inspect(tmp_path,now=1000);assert s['health']=='stopped' and not s['running'] and s['failure']['tokens']==578588


def test_finished_success_is_pending_review_not_training_acceptance(tmp_path):
    prepare(tmp_path);(tmp_path/'report.json').write_text(json.dumps({'stop':None,'results':[{'score':{'success':True}}]}))
    s=m.inspect(tmp_path);assert s['health']=='completed' and not s['accepted_for_training']
