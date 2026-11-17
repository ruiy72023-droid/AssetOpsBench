"""Replay two confirmed software defects on read-only sources; no model or tool execution."""
import argparse
import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))

from industrial_agent.current_report_view_20261117 import restore
from industrial_agent.efficiency import LoopGuard, NoProgress
from industrial_agent.environment.simulator import public_document
from industrial_agent.runtime import TOOLS
from industrial_agent.schemas import Action
from industrial_agent.state.store import Store
from industrial_agent.workorder_delegation import narrow_tools, validate_delegation

BASE = ROOT / 'artifacts/industrial/normal_primary_20261117'
BATCH = BASE / 'teacher3_expert_report_capacity_v1'
FROZEN = Path('/opt/data/private/AssetOpsBench-execution-gates-revision-20261117')


def old_module(name, path):
    spec = importlib.util.spec_from_file_location('industrial_agent._frozen_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def blocked(call, error):
    try:
        call()
    except error:
        return True
    raise AssertionError('expected original rejection or bounded no-progress rejection')


def audit(out):
    sources = {}

    def track(path):
        path = path.resolve()
        sources[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    old_efficiency = old_module('efficiency', track(FROZEN / 'src/industrial_agent/efficiency.py'))
    old_delegation = old_module('delegation', track(FROZEN / 'src/industrial_agent/workorder_delegation.py'))
    raw1 = json.loads(track(BATCH / 'case_01/raw.json').read_text())
    view = None
    for event in raw1['trace']:
        if event['kind'] == 'coordinator_input':
            view = restore(json.loads(event['messages'][-1]['content']))
        action = event.get('action')
        if (event['kind'] == 'coordinator_action' and isinstance(action, dict)
                and '将该工单批准为 APPR' in (action.get('instruction') or '')):
            assert view['state_version'] == action['state_version'] == 120
            action = Action.model_validate(action)
            blocked(lambda: old_delegation.validate_delegation(view, action), PermissionError)
            binding = validate_delegation(view, action)
            permitted = [t['function']['name'] for t in narrow_tools(TOOLS['workorder'], binding)]
            assert binding['intent'] == 'read_or_propose'
            assert not {'execute_workorder', 'execute_control_plan'} & set(permitted)
            wording = {'actual_state_version': 120, 'instruction': action.instruction,
                       'old_software_rejects': True, 'revised_binding': binding,
                       'permitted_tools': permitted, 'execution_or_consent_granted': False}
            break
    else:
        raise AssertionError('actual business proposal not found')

    raw2 = json.loads(track(BATCH / 'case_02/raw.json').read_text())
    checkpoint = track(BATCH / 'case_02/checkpoint/state.sqlite')
    original = sqlite3.connect('file:' + str(checkpoint) + '?mode=ro', uri=True)
    # In-memory only: preserve original visits and observations. No old execute
    # is reopened, and no lifecycle, evidence or device source is rewritten.
    clone = object.__new__(Store)
    clone.connection = sqlite3.connect(':memory:', isolation_level=None)
    original.backup(clone.connection)
    version, payload = original.execute(
        'SELECT state_version,payload_json FROM task_events WHERE state_version=128').fetchone()
    snapshot = {**json.loads(payload)['snapshot'], 'state_version': version}
    assert snapshot['lifecycle'] == 'RUNNING'
    action = next(event['action'] for event in reversed(raw2['trace'])
                  if event['kind'] == 'coordinator_action')
    assert action['state_version'] == 125 and action['workorder_intent'] == 'read_or_propose'
    binding = validate_delegation(snapshot, Action.model_validate(action))
    device = public_document(raw2['device'])
    old_guard = old_efficiency.LoopGuard(clone)
    blocked(lambda: old_guard.before_model('expert:workorder', snapshot, device), old_efficiency.NoProgress)
    old_exhausted = [list(row) for row in clone.connection.execute(
        "SELECT fingerprint,visits FROM efficiency_visits WHERE scope='expert:workorder' AND visits=3")]
    assert len(old_exhausted) == 1
    guard = LoopGuard(clone)
    completed_intent = 'execute_control_plan'
    for _ in range(3):
        guard.before_model('expert:workorder', snapshot, device, workorder_intent=completed_intent)
    blocked(lambda: guard.before_model('expert:workorder', snapshot, device,
            workorder_intent=completed_intent), NoProgress)
    new_fingerprint = guard.before_model('expert:workorder', snapshot, device,
                                        workorder_intent=binding['intent'])
    for _ in range(2):
        guard.before_model('expert:workorder', snapshot, device, workorder_intent=binding['intent'])
    for intent in (completed_intent, binding['intent']):
        blocked(lambda: guard.before_model('expert:workorder', snapshot, device,
                workorder_intent=intent), NoProgress)
    blocked(lambda: old_guard.before_model('expert:workorder', snapshot, device), old_efficiency.NoProgress)
    progress = {'actual_action_state_version': 125, 'actual_pre_failure_snapshot_version': 128,
                'instruction': action['instruction'], 'validated_binding': binding,
                'old_exact_saved_visits': old_exhausted, 'old_blocks_before_new_delegation_generation': True,
                'revised_new_intent_reaches_generation_gate': True, 'revised_fingerprint': new_fingerprint,
                'unchanged_limit_per_intent': 3, 'repeated_and_oscillating_intents_still_blocked': True,
                'original_checkpoint_read_only': True, 'replay_database': ':memory:'}
    original.close()
    clone.connection.close()
    for path in (Path(__file__), ROOT / 'src/industrial_agent/efficiency.py',
                 ROOT / 'src/industrial_agent/runtime.py', ROOT / 'src/industrial_agent/workorder_delegation.py',
                 ROOT / 'tests/industrial/test_delegation_progress_20261117.py',
                 ROOT / 'tests/industrial/test_business_approval_wording_20261117.py'):
        track(path)
    report = {'status': 'two_confirmed_software_defects_replayed_and_locally_repaired',
              'operation_id': 'normal_teacher_ac98e917d121', 'business_wording': wording,
              'delegation_progress': progress, 'sources': sources, 'external_calls': 0,
              'device_tool_execution': False, 'new_training_rows': 0,
              'original_failures_reclassified_or_rescored': False,
              'model_improvement_or_complete_episode_success_proven': False,
              'remaining': ['Conditional future execution phrasing can still trigger the lexical instruction guard.',
                            'Operation IDs and evidence IDs are distinct; no failed fragments admitted.',
                            'No new teacher execution or independent external semantic review authorized by this audit.']}
    out.mkdir(exist_ok=False)
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('status', 'external_calls', 'new_training_rows')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    audit(parser.parse_args().out)
