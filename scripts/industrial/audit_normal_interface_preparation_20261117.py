"""Read-only recovery audit and in-memory interface replay; no model or egress."""
import argparse
import copy
import hashlib
import json
import sqlite3
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from jsonschema import validate, ValidationError
from industrial_agent.runtime import Runtime, TOOLS
from industrial_agent.schemas import Action
from industrial_agent.state.store import Store, Conflict
from industrial_agent.state.protocol import merge_expert
from industrial_agent.expert_context import require_reviewed_sources, expert_view
from industrial_agent.current_report_view_20261117 import restore
from industrial_agent.workorder_delegation import validate_delegation, narrow_tools
from industrial_agent.efficiency import LoopGuard

BASE = ROOT / 'artifacts/industrial/normal_primary_20261117'


@lru_cache(maxsize=None)
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def reject(call, error):
    try:
        call()
    except error:
        return
    raise AssertionError('Expected source or instruction rejection')


def audit(out):
    out.mkdir(exist_ok=False)
    checkpoint = read(BASE / 'teacher_failure_repairs_v1/checkpoint.json')
    checked = {}
    for group in ('stop_files', 'evidence'):
        for name, expected in checkpoint[group].items():
            assert sha(name) == expected, name
            checked[name] = expected
    data = {}
    for name, expected in checkpoint['data'].items():
        assert sha(name) == expected['sha256'], name
        rows = list(map(json.loads, Path(name).read_text().splitlines()))
        assert len(rows) == expected['rows']
        data[name] = expected
    frozen = {}
    for package, count in [('teacher3_expert_report_capacity_v1', 261),
                            ('teacher3_current_report_repair_v2', 225)]:
        entries = read(BASE / package / 'plan.json')['frozen_files']
        assert len(entries) == count
        for name, expected in entries.items():
            assert sha(name) == expected, name
        frozen[package] = len(entries)
    batch = BASE / 'teacher3_expert_report_capacity_v1'
    cfg = read(batch / 'expert_control.json')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'
        rows = db.execute('select r.status,r.actual from reservations r join operation_accounting o '
                          'on o.reservation_id=r.id where o.operation_id=?',
                          (checkpoint['operation_id'],)).fetchall()
        assert len(rows) == 67 and sum(r[1] for r in rows) == 1104609
        assert all(r[1] is not None and r[0] not in ('reserved', 'settling') for r in rows)
        historical_unknown = db.execute("select count(*) from reservations where actual is null "
                                        "and status not in ('reserved','settling')").fetchone()[0]
        inflight = db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]
        assert historical_unknown == 6 and inflight == 0
    processes = subprocess.check_output(['ps', '-eo', 'pid,ppid,etime,args'], text=True)
    active = [p for p in processes.splitlines() if any(s in p for s in
              ('run_normal_primary_20261117.py execute', 'serve_local_coordinator.py',
               'run_verl_4b_sft.py', 'vllm.entrypoints')) and 'ps -eo' not in p]
    assert not active, active

    raw_path = batch / 'case_01/raw.json'
    raw = read(raw_path)
    source = batch / 'case_01/checkpoint/state.sqlite'
    original = sqlite3.connect('file:' + str(source) + '?mode=ro', uri=True)
    clone = object.__new__(Store)
    clone.connection = sqlite3.connect(':memory:', isolation_level=None)
    clone.connection.row_factory = sqlite3.Row
    original.backup(clone.connection)
    original.close()
    receipt = next(r for r in raw['device']['industrial_operations'].values()
                   if r['action'] == 'sim_inspect' and r['execution_status'] == 'applied')
    before = copy.deepcopy(receipt)
    events = []
    rt = object.__new__(Runtime)
    rt.store = clone
    rt.efficiency = LoopGuard(clone)
    # Normal fixture has no scene events; the runtime only reads these files.
    assert not read(source.parent / 'private_scenario.json').get('events')
    rt.env = SimpleNamespace(root=source.parent)
    rt.meter = SimpleNamespace(add=lambda **kw: None)
    rt.event = lambda kind, **kw: events.append({'kind': kind, **kw})
    rt.sim = SimpleNamespace(get_operation=lambda asset, op: copy.deepcopy(receipt)
                             if asset == receipt['asset_id'] and op == receipt['operation_id'] else None)
    try:
        route = rt.execute_tool('monitoring', 'sim_get_operation', {'operation_id': receipt['operation_id']})
        eid = route['evidence_id']
        assert eid.startswith('e_') and receipt['operation_id'].startswith('op_')
        reject(lambda: rt.execute_tool('workorder', 'read_evidence',
               {'evidence_id': receipt['operation_id']}), ValueError)
        e = rt.state()['evidence'][eid]
        # Receipts are already full content in the role view. The explicit
        # per-delegation original-read guard applies to retrieved manual text.
        assert expert_view(rt.state(), 'workorder')['evidence'][eid]['content'] == receipt
        manual_id = next(k for k, v in rt.state()['evidence'].items() if v['source_tool'] == 'search_fault_docs')
        reject(lambda: require_reviewed_sources({'evidence_ids': [manual_id]}, rt.state()['evidence'], set()), ValueError)
        citation = {'evidence_ids': [eid], 'hypotheses': []}
        readback = rt.execute_tool('workorder', 'read_evidence', {
            'evidence_id': eid, 'expected_content_hash': e['content_hash'],
            'expected_source_version': e['source_version']})
        assert readback['content'] == receipt
        require_reviewed_sources(citation, rt.state()['evidence'],
                                  {(eid, e['content_hash'], e['source_version'])})
        reject(lambda: rt.execute_tool('workorder', 'read_evidence',
               {'evidence_id': eid, 'expected_source_version': 'changed'}), Conflict)
        finding = receipt['inspection_result']
        result = {'asset_id': receipt['asset_id'], 'summary': 'Actual saved receipt replay only',
                  'evidence_ids': [eid], 'hypotheses': [{'id': 'replay_cause',
                  'claim': finding['verified_claim'], 'verification_code': finding['finding_code'],
                  'status': 'verified_synthetic', 'support_ids': [eid]}]}
        old_eid = next(k for k, v in rt.state()['evidence'].items() if v['source_tool'] == 'sim_read_state')
        wrong = copy.deepcopy(result)
        wrong['hypotheses'][0]['support_ids'] = [old_eid]
        reject(lambda: merge_expert(clone, 'task', 'knowledge', wrong, rt.state()['state_version']), ValueError)
        merge_expert(clone, 'task', 'knowledge', result, rt.state()['state_version'])
        role_tools = {r: [t['function']['name'] for t in specs] for r, specs in TOOLS.items()}
        assert 'sim_get_operation' not in role_tools['workorder']
        assert all('sim_get_operation' in role_tools[r] for r in ('monitoring', 'knowledge'))
        assert receipt == before and not any(e.get('name', '').startswith('execute') for e in events)
    finally:
        clone.connection.close()

    # Preserve the actual rejected wording. The candidate is a separate new
    # draft instruction, never a rewrite of the failed trajectory.
    view = None
    for event in raw['trace']:
        if event['kind'] == 'coordinator_input':
            view = restore(json.loads(event['messages'][-1]['content']))
        if event['kind'] == 'coordinator_action' and event['action']['state_version'] == 51:
            original_action = event['action']
            break
    reject(lambda: validate_delegation(view, Action.model_validate(original_action)), PermissionError)
    draft = {**original_action, 'instruction': '仅起草供后续审阅，不执行。提出当前证据支持的固定控制步骤；需要未来检查结果才能确定的后续动作作为缺口返回，不放入本提案。'}
    binding = validate_delegation(view, Action.model_validate(draft))
    names = [t['function']['name'] for t in narrow_tools(TOOLS['workorder'], binding)]
    assert not {'execute_workorder', 'execute_control_plan'} & set(names)
    schema = next(t['function']['parameters'] for t in TOOLS['workorder']
                  if t['function']['name'] == 'propose_control_plan')
    fixed = {'steps': [{'action': 'sim_stop', 'arguments': {}},
                       {'action': 'sim_inspect', 'arguments': {'inspection': 'condenser'}}]}
    validate(fixed, schema)
    conditional = copy.deepcopy(fixed)
    conditional['steps'][1]['if'] = 'inspection finding'
    reject(lambda: validate(conditional, schema), ValidationError)
    future = {'steps': [{'action': 'sim_set_parameter', 'arguments': {
        'point': 'temperature_setpoint', 'value': 'choose from future receipt'}}]}
    reject(lambda: validate(future, schema), ValidationError)
    report = {'status': 'local_recovery_and_interface_replay_passed',
              'operation_id': checkpoint['operation_id'], 'requests': 67, 'known_tokens': 1104609,
              'current_unknown': 0, 'global_historical_unknown': historical_unknown, 'inflight': inflight,
              'active_model_or_execution_processes': active, 'frozen_sources_verified': frozen,
              'checked_original_files': checked, 'data': data,
              'receipt_route': {'source': str(raw_path.resolve()), 'source_sha256': sha(raw_path),
                  'original_checkpoint_sha256': sha(source), 'operation_id': receipt['operation_id'],
                  'evidence_id': eid, 'role_tools': role_tools, 'operation_as_evidence_rejected': True,
                  'unread_manual_and_changed_source_rejected': True, 'full_receipt_in_role_view': True,
                  'old_state_as_inspection_proof_rejected': True,
                  'actual_receipt_claim_accepted': True, 'database': ':memory:'},
              'plan_expressibility': {'original_action': original_action, 'new_draft_candidate': draft,
                  'original_ambiguous_instruction_still_rejected': True, 'draft_tools': names,
                  'fixed_steps_accepted': True, 'conditional_and_future_parameter_rejected': True,
                  'conditional_requires_separate_proposals_and_exact_approvals': True},
              'model_or_external_calls': 0, 'new_training_rows': 0, 'model_gain_proven': False,
              'scores_or_original_failures_changed': False, 'new_baseline_sft_grpo_test_started': False,
              'source_files': {str(p.resolve()): sha(p) for p in [Path(__file__),
                  ROOT / 'src/industrial_agent/normal_prompt_20261117.py', ROOT / 'src/industrial_agent/runtime.py']}}
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('status', 'frozen_sources_verified', 'requests',
                     'known_tokens', 'model_or_external_calls', 'new_training_rows')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    audit(parser.parse_args().out.resolve())
