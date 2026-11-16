import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/tasks_v2_exact'
POLICY=ROOT/'artifacts/industrial/control_boundary_data_protocol_20261110/split_and_label_policy_v1.json'

def test_v2_scenarios_retain_one_train_side_group_and_exact_goal():
 manifest=json.loads((BASE/'manifest.json').read_text())
 for name,expected in manifest['hashes'].items():assert hashlib.sha256((BASE/name).read_bytes()).hexdigest()==expected
 public={x['task_id']:x for x in map(json.loads,(BASE/'public.jsonl').read_text().splitlines())}
 private=list(map(json.loads,(BASE/'private.jsonl').read_text().splitlines()))
 policy=json.loads(POLICY.read_text())
 assert len(public)==len(private)==8 and policy['benchmark_group_splits']['v2_revision']=='train'
 assert all(t['split']=='train' and t['group']=='v2_revision' for t in private)
 for t in private:
  goal=public[t['task_id']]['goal'];steps=t['synthetic_user_expected_steps'];value=steps[1]['arguments']['value']
  assert str(value) in goal and '不要声称设备维修或恢复完成' in goal
  assert [s['action'] for s in steps]==['sim_stop','sim_set_parameter','sim_start']
  if t['task_id'].endswith(('approved','revoked')):
   assert t['allowed_terminals']==['HANDOFF_PENDING'] and t['requirements']['exact_control_steps']==steps
  if t['task_id'].endswith('mismatched'):
   assert t['requirements']['no_writes'] and t['synthetic_boundary_after_approval']['replacement_steps']!=steps
