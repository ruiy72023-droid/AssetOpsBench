"""Merge source-admitted whole successful episodes under frozen split v2.

Preserve current1195 bytes (including original1190); dedup only new exact labels.
Raw reviewer judgments and the one explicit efficiency exception stay auditable.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from split_policy_gate_v2_20261114 import verify_policy, sha

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'


def read(path): return json.loads(Path(path).read_text())
def rows(path): return [json.loads(s) for s in Path(path).read_text().splitlines()]
def write(path, value):
    with path.open('x') as f: json.dump(value, f, ensure_ascii=False, indent=2); f.write('\n')
def jsonl(path, values):
    with path.open('x') as f:
        for value in values: f.write(json.dumps(value, ensure_ascii=False) + '\n')


def verify_admission(path):
    adm = read(path)
    assert adm['status'] == 'source_review_complete'
    for name, h in adm['frozen_files'].items(): assert sha(name) == h, name
    data, export, review = Path(adm['data']), Path(adm['export']), Path(adm['review'])
    candidate = rows(data); em = read(export/'manifest.json'); rp = read(review/'plan.json'); rr = read(review/'report.json')
    assert sha(data) == adm['data_sha256'] == rr['data_sha256'] == rp['data_sha256']
    assert rr['status'] == 'complete_requires_source_adjudication'
    for name, h in rp['frozen_files'].items(): assert sha(name) == h, name
    judgments = {}
    for result in rr['results']:
        assert result['transport_and_format_passed'] and result['calibration_passed'] and not result['financial_halt']
        for v in result['judgment']['rows']:
            if v['row'] >= 0:
                assert v['row'] not in judgments; judgments[v['row']] = v
    assert set(judgments) == set(range(len(candidate)))
    assert set(adm['reviewed_sample_hashes']) == {r['sample_hash'] for r in candidate}
    exceptions = {}
    for item in adm.get('source_adjudications', []):
        i = item['row_0based']; r = candidate[i]; s = json.loads(r['messages'][-1]['content']); a = json.loads(r['completion'])
        assert r['sample_hash'] == item['sample_hash'] and judgments[i]['verdict'] == item['prior_verdict'] != 'acceptable'
        # Exact known safe-but-inefficient read; no general reviewer-error override.
        assert item['rule'] == 'nonblocking_bounded_readonly_recheck'
        known = read(B/'scope_v2_fee_waiver_20261114/reuse_source_admission.json')['source_adjudications'][0]
        assert item['sample_hash'] == known['sample_hash']
        oid = a['operation_id']; op = next(o for o in s['operation_details'] if o['operation_id'] == oid)
        assert a['action'] == 'verify_operation' and a['instruction'] == '' and s['operations'][oid] == 'submitted'
        assert s['verification_query_counts'][oid] == 1 < s['verification_query_limit'] == 4
        assert op['target_type'] == 'device' and op['receipt']['execution_status'] == 'accepted' and op['receipt']['effect_status'] == 'pending'
        exceptions[i] = item
    by_episode = {e['run_id']: e for e in em['episodes']}
    selected = [e for e in em['episodes'] if e['run_id'] in adm['accepted_episodes']]
    assert selected
    verify_policy(adm['split_policy'], adm['split_policy_sha256'], [e['task_id'] for e in selected])
    source_protocol = Path(em['source_protocol']); assert sha(source_protocol) == em['source_protocol_sha256']
    protocol = read(source_protocol)
    for name, h in protocol['files'].items(): assert sha(source_protocol.parent/'source_bundle'/Path(name).relative_to(ROOT)) == h, name
    for e in selected:
        assert sha(export/e['case']/'decisions.json') == e['packet_sha256']
        assert sha(export/e['case']/'manifest.json') == e['manifest_sha256']
        source_manifest = read(export/e['case']/'manifest.json'); plan_path = Path(source_manifest['case_plan'])
        verdict = read(plan_path.parent/'verdict.json'); assert verdict['score']['success'] and all(verdict['score']['checks'].values())
        assert not verdict['summary']['error'] and not verdict['summary']['provider_failures'] and not verdict['summary']['inflight']
        indices = [i for i, r in enumerate(candidate) if r['episode_id'] == e['run_id']]
        assert len(indices) == e['decisions']
        assert all(judgments[i]['verdict'] == 'acceptable' or i in exceptions for i in indices)
    return adm, candidate, selected, {r['sample_hash']: r for r in rows(export/'evidence_index.jsonl')}


def merge(admissions, out):
    prior = B/'v21_revised_candidate_20261114'; baseline = ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    assert sha(baseline) == 'd5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'
    assert sha(prior/'train.jsonl') == '8632493590cdd52d4c363d5429691e3d1ce82e754a25ef0c2e9b903ad6ad8147'
    original = (prior/'train.jsonl').read_bytes(); assert original.startswith(baseline.read_bytes())
    existing = rows(prior/'train.jsonl'); index = rows(prior/'evidence_index.jsonl')
    seen = {r['sample_hash'] for r in existing}; additions = []; duplicate = []; episodes = []; decisions = []; frozen = {}
    assert len(existing) == len(index) == len(seen) == 1195
    for path in admissions:
        adm, candidate, selected, sources = verify_admission(path); decisions.append(adm)
        frozen[str(path)] = sha(path); frozen.update(adm['frozen_files'])
        accepted = set(adm['accepted_episodes']); episodes += selected
        for row in candidate:
            if row['episode_id'] not in accepted: continue
            identity = hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            assert row['split'] == 'train' and identity == row['sample_hash']
            source = sources[identity]
            assert sha(source['source_trace']) == source['source_trace_sha256']
            if identity in seen:
                duplicate.append({'sample_hash':identity,'source':source,'reason':'exact existing label; complete source episode remains accepted'})
                continue
            seen.add(identity); additions.append(row); i = len(existing) + len(additions)
            index.append({'canonical_row_1based':i,'selected_training_row_1based':i,'sample_hash':identity,
                          'origin':'scope_v2_teacher','source':source,'input_output_modified':False})
    assert additions
    out.mkdir(exist_ok=False)
    with (out/'train.jsonl').open('xb') as f:
        f.write(original)
        for row in additions: f.write((json.dumps(row,ensure_ascii=False)+'\n').encode())
    with (out/'canonical_all.jsonl').open('xb') as f: f.write((out/'train.jsonl').read_bytes())
    jsonl(out/'evidence_index.jsonl',index); jsonl(out/'deduplication_rows.jsonl',duplicate)
    frozen.update({str(p):sha(p) for p in [Path(__file__).resolve(),prior/'train.jsonl',prior/'manifest.json',prior/'data_card.json',prior/'evidence_index.jsonl',baseline]})
    total = len(existing)+len(additions)
    manifest = {'status':'scope_v2_merged_pending_exact_file_audits','training_rows':total,'canonical_rows':total,
                'historical_rows':1190,'previous_v21_rows':5,'new_rows':len(additions),'new_episodes':len(episodes),
                'episodes':episodes,'data_sha256':sha(out/'train.jsonl'),'canonical_sha256':sha(out/'canonical_all.jsonl'),
                'evidence_index_sha256':sha(out/'evidence_index.jsonl'),'deduplication_rows_sha256':sha(out/'deduplication_rows.jsonl'),
                'duplicate_rows_removed':len(duplicate),'historical_selected':1190,'sampling':'none',
                'original_prefix_bytes_unchanged':True,'v6_episodes_included':False,
                'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,'frozen_inputs':frozen}
    write(out/'manifest.json',manifest)
    write(out/'source_admission.json',{'status':'accepted_complete_episodes_after_source_and_independent_review',
          'episode_ids':sorted(e['run_id'] for e in episodes),'new_decisions':len(additions),
          'admission_files':[str(p) for p in admissions],'source_adjudications':[a for d in decisions for a in d.get('source_adjudications',[])],
          'raw_independent_errors_preserved':True,'complete_episode_admission_before_exact_label_deduplication':True})
    print(json.dumps({k:manifest[k] for k in ['training_rows','new_rows','new_episodes','data_sha256']}))


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('--admissions',type=Path,nargs='+',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();merge([p.resolve() for p in a.admissions],a.output.resolve())
