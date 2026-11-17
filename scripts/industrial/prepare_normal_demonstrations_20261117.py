"""Read-only evidence audit and sealed, non-executable recollection proposal. No API calls."""
import copy
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from industrial_agent.state_provenance_20261117 import messages, VERSION
from industrial_agent.evaluation_pause_policy_20261117 import POLICY
BASE = Path('/opt/data/private/AssetOpsBench/artifacts/industrial/normal_primary_20261117')
OUT = BASE/'demonstration_preparation_v1'

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write(name, obj):
    with (OUT/name).open('x') as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write('\n')

def main():
    OUT.mkdir(exist_ok=False)
    report = json.loads((BASE/'COORDINATOR_IMPROVEMENT_RESULT_V2_20261117.json').read_text())
    frozen = {p: {'expected': h, 'actual': sha(p) if Path(p).is_file() else None}
              for p, h in report['source_files'].items()}
    stops = [BASE/'base9/STOP_REQUESTED.json', BASE/'base9_budget_revision/STOP_REQUESTED.json',
             BASE.parent/'execution_20261116/base_dev42/STOP_REQUESTED.json']
    assert all(p.is_file() for p in stops)
    data = BASE.parent/'execution_20261116/final_candidate/conservative_train_view.jsonl'
    assert sha(data) == '74254a8fdca0e5d5826a17d8a6d644366341e0a84a71c602db39678331126189'
    rows = list(map(json.loads, data.read_text().splitlines()))
    conflicts = []
    # Exhaustive presentation preservation, not an accuracy/semantic test.
    for i, row in enumerate(rows):
        state = json.loads(row['messages'][-1]['content'])
        schema = json.JSONDecoder().raw_decode(row['messages'][0]['content'].split('Schema: ', 1)[1])[0]
        before = copy.deepcopy(state)
        rendered = messages(state, schema)
        assert json.loads(rendered[-1]['content'])['current_state'] == state == before
        assert json.dumps(schema, ensure_ascii=False) in rendered[0]['content']
        approved = [o for o in state.get('approval_options', []) if o['status'] == 'already_approved']
        for role, result in state.get('expert_results', {}).items():
            text = json.dumps({k: result.get(k) for k in ('summary', 'gaps')}, ensure_ascii=False).lower()
            markers = [m for m in ('等待', '待协调', 'awaiting', 'pending approval') if m in text]
            if approved and markers:
                conflicts.append({'train_row0': i, 'episode_id': row['episode_id'], 'role': role,
                                  'approved_options': approved, 'text_markers': markers,
                                  'classification': 'potential_temporal_conflict_requires_semantic_check'})
    control = json.loads((BASE/'base9_budget_revision/expert_control.json').read_text())
    scopes = {}
    with sqlite3.connect('file:'+control['ledger_path']+'?mode=ro', uri=True) as db:
        for name in ('teacher3', 'base9', 'base9_budget_revision'):
            cfg = json.loads((BASE/name/'expert_control.json').read_text())
            batch = cfg['batch_id']
            status = list(db.execute('SELECT status,count(*),sum(actual),sum(reserved) FROM reservations WHERE batch=? GROUP BY status', (batch,)))
            scopes[name] = {'batch_id': batch, 'status_counts_tokens': status,
                            'inflight': db.execute("SELECT count(*) FROM reservations WHERE batch=? AND status='reserved'", (batch,)).fetchone()[0],
                            'unknown_actual': db.execute('SELECT count(*) FROM reservations WHERE batch=? AND actual IS NULL', (batch,)).fetchone()[0]}
        global_status = list(db.execute('SELECT status,count(*) FROM reservations GROUP BY status'))
    summary = json.loads((BASE/'teacher3/summary.json').read_text())
    plan = json.loads((BASE/'teacher3/plan.json').read_text())
    cases = []
    for i, case in enumerate(plan['cases']):
        old = case['public']['task_id']
        result = summary['results'][i]
        assert result['task_id'] == old
        cases.append({'order': i+1, 'new_attempt_id': 'normal_demonstration_v1_%02d' % (i+1),
                      'old_task_id': old, 'old_run_id': case['run_id'],
                      'old_result_sha256': sha(BASE/'teacher3'/('case_%02d' % (i+1))/'result.json') if (BASE/'teacher3'/('case_%02d' % (i+1))/'result.json').exists() else None,
                      'old_failure_checks': result['failed_checks'],
                      'public': case['public'], 'private': case['private'],
                      'same_task_new_attempt': True})
    inputs = [Path(__file__), ROOT/'src/industrial_agent/state_provenance_20261117.py',
              ROOT/'src/industrial_agent/normal_prompt_20261117.py',
              ROOT/'scripts/industrial/run_normal_primary_20261117.py',
              ROOT/'src/industrial_agent/evaluation_pause_policy_20261117.py',
              ROOT/'configs/industrial/normal_expert_cap16384_max_20261117.yaml',
              BASE/'teacher3/plan.json', BASE/'teacher3/summary.json',
              BASE/'expert_budget_selection_v2.json', data]
    proposal = {'status': 'prepared_NOT_AUTHORIZED_NOT_EXECUTABLE', 'parent_commit': '5609fbf',
                'worktree': str(ROOT), 'cases': cases,
                'no_task_or_score_change': True, 'attempts_each': 1, 'automatic_retry': False,
                'teacher': {'model': 'glm-5.3', 'max_tokens': 4096, 'reasoning_effort': 'low'},
                'expert': {'model': 'glm-5.3-flash', 'max_tokens': 16384, 'reasoning_effort': 'max',
                           'http_timeout_seconds': 900, 'selection_limit': 'next-reply evidence only; complete episode reliability unproven'},
                'presentation_candidate': VERSION, 'presentation_accepted_for_baseline': False,
                'budget_per_task': {'coordinator_steps':60, 'expert_steps_per_delegation':8, 'tool_calls':240,
                                    'api_calls':120, 'input_plus_output_tokens':1280000, 'active_wall_seconds':14400},
                'campaign_max_requests':360, 'campaign_max_tokens':3840000,
                'pause_policy': POLICY, 'stop_on_infrastructure_unknown_or_inflight': True,
                'on_pause': 'Keep unfinished tasks unexecuted; diagnose. Never refill success quota.',
                'egress': 'Public goal, visible state, tool schemas, retrieved excerpts, synthetic grants and history only; exclude private/scoring records and credentials.',
                'authorization': {'new_exact_scope_required':True, 'old_grants_reusable':False, 'approved':False},
                'admission': ['Complete episode only, raw request/response/usage/receipt/source hashes reconciled',
                              'Independent full-episode semantic and knowledge-use review; alternative valid routes accepted',
                              'Review scope and package size must be frozen and approved before external review',
                              'Append only to a NEW training version; preserve old bytes and 251 exclusions'],
                'remaining_before_execute': ['wire and verify candidate runtime variant',
                                             'fresh exact executor/source bundle and accounting scope freeze',
                                             'local full-workflow and negative authorization checks under that bundle',
                                             'exact independent review package and budget',
                                             'new explicit egress approval for this proposal; old scope consumed'],
                'sft_grpo_test_allowed': False, 'new_external_requests':0,
                'sources': {str(p):sha(p) for p in inputs}}
    write('batch_proposal.json', proposal)
    processes = subprocess.check_output(['ps', '-eo', 'pid,ppid,etime,args'], text=True)
    active = [line for line in processes.splitlines() if any(s in line for s in ('run_normal_primary_20261117.py execute', 'serve_local_coordinator.py', 'run_verl_4b_sft.py', 'vllm.entrypoints')) and 'prepare_normal_demonstrations' not in line]
    audit = {'status':'completed_read_only_local_preparation', 'process_matches':active,
             'stop_files':{str(p):sha(p) for p in stops}, 'frozen_sources_count':len(frozen),
             'frozen_source_mismatches':{p:r for p,r in frozen.items() if r['expected']!=r['actual']},
             'scoped_ledger':scopes, 'global_ledger_status_counts':global_status,
             'training_rows_preserved':len(rows), 'training_sha256':sha(data),
             'potential_conflict_rows':conflicts, 'potential_conflict_count':len(conflicts),
             'conflict_is_not_causal_proof': True, 'new_model_calls':0,
             'new_training_rows':0, 'batch_proposal_sha256':sha(OUT/'batch_proposal.json'),
             'baseline_resumed':False, 'sft_grpo_test_started':False}
    write('audit.json', audit)
    print(json.dumps({k:audit[k] for k in ('frozen_sources_count','frozen_source_mismatches','scoped_ledger','global_ledger_status_counts','training_rows_preserved','potential_conflict_count')}, ensure_ascii=False))

if __name__ == '__main__':
    main()
