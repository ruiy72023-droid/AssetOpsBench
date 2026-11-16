"""Offline receipt/source adjudication and one append-only V21 merge. No HTTP."""
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'scripts/industrial')]
from audit_teacher_data import trace_samples
from audit_public_input_scope_v2_20261114 import lineage_records, public_input_issues
from industrial_agent.runtime import parse_json
from industrial_agent.schemas import Action
from industrial_agent.source_bound_judge_20261114 import value_sha
from industrial_agent.workorder_delegation import validate_delegation
from review_diversity_semantics_v3_20261114 import validate
from split_policy_gate_v2_20261114 import verify_policy

B = ROOT/'artifacts/industrial/data_diversity_revision_20261113'
OP = B/'v21_remaining4_execution_20261115'
REVIEW = OP/'deepseek_exact_review'
SOURCE = OP/'post_batch_local_review_v2'
PRIOR = B/'scope_v2_final_candidate_20261114'
LOCAL = B/'v21_local_acceptance_20261115'
OUT = B/'v21_final_candidate_20261115'

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_text())
def rows(p): return list(map(json.loads, Path(p).read_text().splitlines()))
def write(p, v):
    with p.open('x') as f: json.dump(v, f, ensure_ascii=False, indent=2); f.write('\n')
def jsonl(p, values):
    with p.open('x') as f:
        for v in values: f.write(json.dumps(v, ensure_ascii=False)+'\n')

def finalize():
    assert not OUT.exists(), 'One merge only; preserve previous delivery.'
    assert (REVIEW/'OPERATION_CLOSED.json').exists()
    manifest = read(REVIEW/'manifest.json')
    for p, h in manifest['files'].items(): assert sha(p) == h, p
    plan = read(REVIEW/'plan.json'); report = read(REVIEW/'report.json')
    grant = read(REVIEW/'approved_grant.json')
    assert grant['approved'] and grant['manifest_sha256'] == sha(REVIEW/'manifest.json')
    assert report['operation_id'] == manifest['operation_id'] == grant['operation_id']
    assert report['stop'] is None and len(report['results']) == len(plan['cases']) == grant['calls'] == 9
    assert sha(SOURCE/'train_candidate_not_admitted.jsonl') == plan['data_sha256'] == grant['data_sha256']
    candidate = rows(SOURCE/'train_candidate_not_admitted.jsonl'); source = rows(SOURCE/'row_sources.jsonl')
    assert len(candidate) == len(source) == plan['rows'] == 17
    cfg = read(REVIEW/'review_control.json'); judgments = {}; receipts = []
    requests = rows(REVIEW/'review.api.jsonl')
    assert len(requests) == 9 and len({r['reservation_id'] for r in requests}) == 9
    frozen = dict(manifest['files'])
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger = [dict(r) for r in db.execute('SELECT o.reservation_id,o.model,o.usage_json,r.actual,r.status FROM operation_accounting o JOIN reservations r ON o.reservation_id=r.id WHERE o.operation_id=?', (report['operation_id'],))]
        byid = {r['reservation_id']: r for r in ledger}
        assert len(ledger) == 9
        assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0] == 0
        for case, result, request in zip(plan['cases'], report['results'], requests):
            assert case['case_id'] == result['case_id'] == request['case_id']
            assert case['body']['reasoning_effort'] == 'low' and value_sha(case['body']) == case['body_sha256'] == request['body_sha256']
            assert read(REVIEW/(case['case_id']+'.json')) == result
            assert not result['error'] and not result['settlement_halt']
            assert result['transport_and_format_passed'] and result['calibration_passed']
            rid = result['reservation_id']; assert rid == request['reservation_id']
            response_path = REVIEW/(rid+'_response.json'); response = read(response_path)
            raw = base64.b64decode(response['raw_response_b64'], validate=True)
            assert hashlib.sha256(raw).hexdigest() == response['raw_response_sha256']
            assert json.loads(raw) == response['data'] and response['body_sha256'] == case['body_sha256']
            data = response['data']; receipt = byid[rid]
            assert response['http_status'] == 200 and data['model'] == receipt['model'] == 'deepseek-flash'
            assert data['choices'][0]['finish_reason'] == 'stop'
            assert data['usage'] == result['usage'] == json.loads(receipt['usage_json'])
            assert receipt['status'] == 'http_200' and receipt['actual'] == data['usage']['total_tokens']
            judged = validate(data['choices'][0]['message'], case['rows'])
            assert judged == result['judgment']
            for judgment in judged['rows']:
                i = judgment['row']; assert i not in judgments; judgments[i] = judgment
            receipts.append({'case_id':case['case_id'], 'reservation_id':rid, 'actual_tokens':receipt['actual'], 'response_sha256':sha(response_path)})
            for p in [response_path, REVIEW/(case['case_id']+'.json')]: frozen[str(p)] = sha(p)
    assert set(judgments) == set(range(17))
    accepted = []; excluded = []; provenance = []
    policy = B/'split_scope_review_v2_20261114/policy.json'
    verify_policy(policy, sha(policy), [e['task_id'] for e in plan['episodes']])
    entries = {e['task_id']:e for e in read(OP/'manifest.json')['cases']}
    for episode in plan['episodes']:
        case = Path(entries[episode['task_id']]['directory']); verdict = read(case/'verdict.json')
        assert verdict['score']['success'] and all(verdict['score']['checks'].values())
        assert verdict['summary']['lifecycle'] == 'WAITING_USER' and not verdict['summary']['error']
        assert not verdict['summary']['provider_failures'] and not verdict['summary']['inflight']
        assert not verdict['summary']['budget']['unknown_usage_calls']
        checkpoint = case/'checkpoint'; cm = read(checkpoint/'manifest.json')
        for p,h in cm['files'].items(): assert sha(checkpoint/p) == h
        trace_path = checkpoint/'trace.jsonl'; trace = rows(trace_path)
        actual_samples = trace_samples(trace); lineage = lineage_records(checkpoint)
        indices = [i for i,r in enumerate(candidate) if r['episode_id'] == episode['episode_id']]
        assert indices == episode['rows_0based']
        # Accepted decisions are exactly the complete exported source episode.
        assert {candidate[i]['sample_hash'] for i in indices} == set(actual_samples)
        for i in indices:
            row = candidate[i]; src = source[i]; identity = value_sha([row['messages'], row['completion']])
            # value_sha uses compact serialization; sample_hash historically uses default separators.
            identity = hashlib.sha256(json.dumps([row['messages'],row['completion']],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            assert identity == row['sample_hash'] == src['sample_hash']
            assert sha(trace_path) == src['trace_sha256'] and row['source_trace'] == str(trace_path)
            inp = src['source_input_line_1based']-1; end = src['source_result_line_1based']-1
            assert actual_samples[identity] == {'input_index':inp,'result_index':end,'context_state_version':row['source_state_version']}
            assert trace[inp]['messages'] == row['messages'] and trace[end]['kind'] == 'action_result'
            assert not any(t['kind']=='action_rejected' for t in trace[inp:end])
            outputs = [t for t in trace[inp:end] if t['kind']=='coordinator_output']
            assert len(outputs) == 1
            action = Action.model_validate(parse_json(outputs[0]['message']['content']))
            assert action.model_dump() == json.loads(row['completion'])
            state = json.loads(row['messages'][-1]['content'])
            assert state['state_version'] == action.state_version == row['source_state_version']
            assert not public_input_issues(row['messages'], records=lineage, state_version=action.state_version)
            if action.action == 'delegate_workorder': validate_delegation(state,action)
            provenance.append({**src, 'review_case_id':next(c['case_id'] for c in plan['cases'] if i in c['rows']), 'raw_judgment':judgments[i], 'source_trace':str(trace_path), 'input_output_modified':False})
        objections = [judgments[i] for i in indices if judgments[i]['verdict'] != 'acceptable']
        if objections: excluded.append({**episode,'objections':objections,'reason':'whole episode excluded; no retry'})
        else: accepted.append(episode)
    original = (PRIOR/'train.jsonl').read_bytes(); viewbytes = (LOCAL/'conservative_train_view.jsonl').read_bytes()
    assert sha(PRIOR/'train.jsonl') == '8dc06b74cb89f7082c5a6ebe561e285f0d686b227c5759880cf6bd89f88fbe05'
    assert sha(LOCAL/'conservative_train_view.jsonl') == 'b5e8d8722988cf45c954e13e378a7b90ff95c41dd371bce7e8b757aa52f81ce9'
    existing = rows(PRIOR/'train.jsonl'); oldview = rows(LOCAL/'conservative_train_view.jsonl')
    index = rows(PRIOR/'evidence_index.jsonl'); decisions = rows(LOCAL/'row_decisions.jsonl')
    seen = {r['sample_hash'] for r in existing}; additions = []; duplicates = []
    admitted = {e['episode_id'] for e in accepted}
    rawlines = (SOURCE/'train_candidate_not_admitted.jsonl').read_bytes().splitlines(keepends=True)
    for i,row in enumerate(candidate):
        if row['episode_id'] not in admitted: continue
        if row['sample_hash'] in seen:
            duplicates.append(provenance[i]); continue
        seen.add(row['sample_hash']); additions.append(rawlines[i])
        c = len(existing)+len(additions); v = len(oldview)+len(additions)
        index.append({'canonical_row_1based':c,'selected_training_row_1based':c,'sample_hash':row['sample_hash'],'origin':'v21_first5_remaining4_reviewed','source':provenance[i],'input_output_modified':False})
        decisions.append({'canonical_row_1based':c,'view_row_1based':v,'decision':'retain','reason':'new_source_and_independent_review_accepted_complete_episode','sample_hash':row['sample_hash'],'canonical_line_sha256':hashlib.sha256(rawlines[i]).hexdigest(),'episode_id':row['episode_id'],'family':row['group'],'action':json.loads(row['completion'])['action'],'source_mapping':index[-1]})
    OUT.mkdir()
    (OUT/'train.jsonl').write_bytes(original+b''.join(additions))
    (OUT/'canonical_all.jsonl').write_bytes((OUT/'train.jsonl').read_bytes())
    (OUT/'conservative_train_view.jsonl').write_bytes(viewbytes+b''.join(additions))
    jsonl(OUT/'evidence_index.jsonl',index); jsonl(OUT/'row_decisions.jsonl',decisions); jsonl(OUT/'new_row_review_sources.jsonl',provenance)
    for p in [Path(__file__).resolve(), policy, PRIOR/'train.jsonl', PRIOR/'manifest.json', PRIOR/'data_card.json', PRIOR/'evidence_index.jsonl', LOCAL/'conservative_train_view.jsonl', LOCAL/'row_decisions.jsonl', LOCAL/'sampling_decision.json', REVIEW/'manifest.json', REVIEW/'report.json', REVIEW/'approved_grant.json', REVIEW/'review.api.jsonl']:
        frozen[str(p)] = sha(p)
    admission = {'status':'whole_episode_source_review_complete','accepted_episodes':accepted,'excluded_episodes':excluded,'raw_verdict_counts':dict(Counter(j['verdict'] for j in judgments.values())),'raw_labels_modified':False,'source_overrides':[],'exact_duplicates':duplicates,'receipt_ledger_crosschecks':receipts,'deepseek_calls':len(receipts),'deepseek_actual_tokens':sum(r['actual_tokens'] for r in receipts),'inflight':0,'unknown_usage':0,'high_requests_sent':0,'failed10_rerun':False,'accepted_for_sft':False,'frozen_files':frozen}
    write(OUT/'source_admission.json',admission)
    prior_manifest = read(PRIOR/'manifest.json')
    episodes = prior_manifest['episodes'] + [{'task_id':e['task_id'],'run_id':e['episode_id'],'decisions':len(e['rows_0based'])} for e in accepted]
    write(OUT/'manifest.json',{'status':'merged_pending_exact_file_audits','training_rows':len(existing)+len(additions),'canonical_rows':len(existing)+len(additions),'view_rows':len(oldview)+len(additions),'data_sha256':sha(OUT/'train.jsonl'),'canonical_sha256':sha(OUT/'canonical_all.jsonl'),'view_sha256':sha(OUT/'conservative_train_view.jsonl'),'new_rows':len(additions),'new_episodes':len(accepted),'episodes':episodes,'original1283_bytes_prefix_preserved':True,'original1032_view_bytes_prefix_preserved':True,'sampling':'prior251 readonly redundant verify rows excluded; all new accepted rows retained','accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,'frozen_inputs':{str(OUT/'source_admission.json'):sha(OUT/'source_admission.json'),**frozen}})
    print(json.dumps({'canonical_rows':len(existing)+len(additions),'view_rows':len(oldview)+len(additions),'new_episodes':len(accepted),'review_verdicts':admission['raw_verdict_counts'],'deepseek_actual_tokens':admission['deepseek_actual_tokens']}))

if __name__ == '__main__': finalize()
