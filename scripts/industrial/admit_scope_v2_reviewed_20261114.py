"""Register whole-episode outcomes after one source-bound independent review.

Only unanimous raw acceptable labels are automatically admitted. Disputes remain
explicit gaps unless a separate source decision is made; no reviewer retries.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from split_policy_gate_v2_20261114 import sha, verify_policy

ROOT = Path(__file__).resolve().parents[2]
B = ROOT/'artifacts/industrial/data_diversity_revision_20261113'


def main(export, review, output):
    data = export/'train_candidate.jsonl'
    rows = [json.loads(s) for s in data.read_text().splitlines()]
    em = json.loads((export/'manifest.json').read_text())
    rp = json.loads((review/'plan.json').read_text()); rr = json.loads((review/'report.json').read_text())
    assert sha(data) == em['data_sha256'] == rp['data_sha256'] == rr['data_sha256']
    assert rr['status'] == 'complete_requires_source_adjudication'
    for name,h in rp['frozen_files'].items(): assert sha(name) == h, name
    labels = {}
    for result in rr['results']:
        assert result['transport_and_format_passed'] and result['calibration_passed'] and not result['financial_halt']
        for v in result['judgment']['rows']:
            if v['row'] >= 0:
                assert v['row'] not in labels; labels[v['row']] = v
    assert set(labels) == set(range(len(rows)))
    accepted = []; excluded = []; frozen = [Path(__file__).resolve(), data, export/'manifest.json',
         export/'evidence_index.jsonl', review/'plan.json', review/'report.json']
    policy = B/'split_scope_review_v2_20261114/policy.json'
    for episode in em['episodes']:
        indices = [i for i,r in enumerate(rows) if r['episode_id'] == episode['run_id']]
        assert len(indices) == episode['decisions']
        packet = export/episode['case']; manifest = json.loads((packet/'manifest.json').read_text())
        assert sha(packet/'decisions.json') == episode['packet_sha256']
        assert sha(packet/'manifest.json') == episode['manifest_sha256']
        verdict_path = Path(manifest['case_plan']).parent/'verdict.json'
        verdict = json.loads(verdict_path.read_text()); assert verdict['score']['success'] and all(verdict['score']['checks'].values())
        verify_policy(policy,sha(policy),[episode['task_id']])
        frozen += [packet/'decisions.json',packet/'manifest.json',verdict_path]
        objections = [{'row_0based':i, 'sample_hash':rows[i]['sample_hash'], **labels[i]}
                      for i in indices if labels[i]['verdict'] != 'acceptable']
        if objections:
            excluded.append({'episode_id':episode['run_id'], 'task_id':episode['task_id'],
                             'reason':'independent semantic objections; preserve full episode, exclude whole, no rerun',
                             'objections':objections})
        else:
            accepted.append(episode['run_id'])
    frozen += [policy]
    frozen += [review/(c['case_id']+'.json') for c in rp['cases']]
    decision = {'status':'source_review_complete', 'data':str(data),'data_sha256':sha(data),
                'export':str(export), 'review':str(review), 'split_policy':str(policy), 'split_policy_sha256':sha(policy),
                'reviewed_sample_hashes':[r['sample_hash'] for r in rows], 'accepted_episodes':accepted,
                'excluded_episodes':excluded, 'whole_episode_admission_only':True,
                'independent_raw_verdicts':dict(Counter(v['verdict'] for v in labels.values())),
                'source_adjudications':[], 'raw_labels_changed':False,
                'frozen_files':{str(p):sha(p) for p in frozen}}
    with output.open('x') as f: json.dump(decision,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'accepted_episodes':len(accepted),'excluded_episodes':len(excluded),'raw':decision['independent_raw_verdicts']}))


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('--export',type=Path,required=True);p.add_argument('--review',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();main(a.export.resolve(),a.review.resolve(),a.output.resolve())
