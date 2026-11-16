"""Offline reset audit. Never opens a live run or sends a request."""
import copy
import hashlib
import itertools
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from industrial_agent.state.planning import bind_expert
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'

class SnapshotStore:
    def __init__(self, state): self.state = copy.deepcopy(state)
    def load_task(self, task): return copy.deepcopy(self.state)
    def update_task(self, task, version, **changes):
        assert version == self.state['state_version']
        self.state.update({k:v for k,v in changes.items() if k not in {'event_id','event_kind'}})
        self.state['state_version'] += 1

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    out = B / 'reset_independent_audit_20261114'
    out.mkdir(exist_ok=False)
    snapshot = json.loads((B/'handoff_snapshot_20261114_reset.json').read_text())
    matches = {p:sha(p)==h for p,h in snapshot['files'].items()}
    assert all(matches.values())
    case = B/'teacher_delay_pilot_v21_20261114/case_01/checkpoint'
    manifest = json.loads((case/'manifest.json').read_text())
    checkpoint = {name:sha(case/name)==h for name,h in manifest['files'].items()}
    assert all(checkpoint.values())
    trace = [json.loads(line) for line in (case/'trace.jsonl').read_text().splitlines()]
    state = json.loads(trace[367]['messages'][-1]['content'])
    result = trace[366]['result']
    permutations = []
    for ids in itertools.permutations(result['evidence_ids']):
        store = SnapshotStore(state)
        node = bind_expert(store,'task','monitoring',{**result,'evidence_ids':list(ids)})
        permutations.append({'evidence_ids':ids,'business_versions':node['business_versions'],
                             'status':node['status'],'reason':node['invalidation_reason']})
    assert {r['status'] for r in permutations} == {'ready','stale'}
    protection = json.loads((B/'split_protection_v1_20261114/report.json').read_text())
    allowed = set(protection['allowed_task_ids'])
    candidates = []
    for report in sorted(B.glob('teacher_*/report.json')):
        for item in json.loads(report.read_text()).get('results',[]):
            if item.get('score',{}).get('success'):
                candidates.append({'report':str(report),'task_id':item['task_id'],
                    'run_id':item['summary']['run_id'],'training_eligible':item['task_id'] in allowed,
                    'semantic_admission':False})
    report = {'status':'independently_reproduced_scope_reset', 'handoff_hash_matches':matches,
        'v21_checkpoint_hash_matches':checkpoint, 'original_rows':sum(1 for _ in Path(next(p for p in matches if p.endswith('/train.jsonl'))).open()),
        'v21_reproduction':{'source_trace_sha256':sha(case/'trace.jsonl'),
            'result_line_1based':367,'following_state_line_1based':368,
            'permutations':permutations,'confirmed':'Identical evidence set yields ready or stale depending on iteration order. Mixed old15/current17 evidence cannot safely be resolved by last-wins.',
            'not_proven':'Historical evidence may be appropriate as causal context. This reproduction does not prove it can be ignored as an authorization dependency.',
            'loop_guard':'Plan-node readiness is absent from LoopGuard facts. Trace shows successful monitoring refresh before NoProgress. This is an independent recovery-path concern; no protection disabled.',
            'budget':'1091060 actual tokens and 83 calls; provider_failures empty, unknown0/inflight0. No resource-precheck termination in this case.',
            'decision':'Exclude complete V21 episode. Require explicit historical/current evidence semantics before collecting affected closure cases; do not globally gate unrelated data review.'},
        'successful_candidates':candidates,'v17_delay_success_training_eligible':'diversity_train_22' in allowed,
        'provenance_source_sha256':sha(ROOT/'src/industrial_agent/state/planning.py'),
        'loop_guard_source_sha256':sha(ROOT/'src/industrial_agent/efficiency.py'),
        'runtime_modified':False,'paid_requests':0,'dev42_started_by_this_audit':False}
    report['frozen_files']={str(p):sha(p) for p in [Path(__file__),B/'handoff_snapshot_20261114_reset.json',case/'manifest.json',B/'split_protection_v1_20261114/report.json']}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'hashes_matched':all(matches.values()),'checkpoint_files':len(checkpoint),'order_dependent_outcomes':sorted({r['status'] for r in permutations}),'successful_historical_episodes':len(candidates),'v17_delay_eligible':report['v17_delay_success_training_eligible']}))
if __name__ == '__main__': main()
