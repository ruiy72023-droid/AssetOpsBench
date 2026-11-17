"""Local successor audit. Does not reserve usage, grant egress or execute models."""
import copy
import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
BASE = Path('/opt/data/private/AssetOpsBench/artifacts/industrial/normal_primary_20261117')
OUT = BASE/'demonstration_preparation_v3'
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_text())
def write(name, value):
    with (OUT/name).open('x') as f: json.dump(value, f, ensure_ascii=False, indent=2); f.write('\n')
def main():
    OUT.mkdir(exist_ok=False)
    previous = BASE/'demonstration_preparation_v1'
    old = read(previous/'audit.json')
    report = read(BASE/'COORDINATOR_IMPROVEMENT_RESULT_V2_20261117.json')
    mismatch = {p:{'expected':h,'actual':sha(p) if Path(p).is_file() else None}
                for p,h in report['source_files'].items() if not Path(p).is_file() or sha(p)!=h}
    assert not mismatch, mismatch
    control = read(BASE/'teacher3/expert_control.json'); receipts=Path(control['receipt_directory'])
    plans = {n:read(BASE/n/'plan.json') for n in ('teacher3','base9','base9_budget_revision')}
    operation_names={p['operation_id']:n for n,p in plans.items()}
    reserved={n:{} for n in plans}
    # batch_id is shared by historical operations. Scope by immutable reservation operation_id.
    for path in receipts.glob('*_reserved.json'):
        receipt=read(path); name=operation_names.get(receipt.get('operation_id'))
        if name: reserved[name][receipt['reservation_id']]=(path,receipt)
    ledger={}; hashes={}; unindexed=[]
    with sqlite3.connect('file:'+control['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        global_status=list(db.execute('select status,count(*) from reservations group by status'))
        global_unknown=db.execute('select count(*) from reservations where actual is NULL').fetchone()[0]
        global_inflight=db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]
        for name,items in reserved.items():
            details=[]
            response_ids={p.name.removesuffix('_response.json') for p in (BASE/name).glob('case_*/*_response.json')}
            assert response_ids==set(items), (name,'response vs operation receipt mismatch')
            response_paths={p.name.removesuffix('_response.json'):p for p in (BASE/name).glob('case_*/*_response.json')}
            for rid,(path,r) in sorted(items.items()):
                settled=receipts/(rid+'_settled.json'); s=read(settled)
                row=db.execute('select actual,status,reserved from reservations where id=?',(rid,)).fetchone()
                assert row and row[0]==s['reported_tokens'] and row[1]=='http_200'
                assert read(response_paths[rid])['data']['usage']['total_tokens']==row[0]
                hashes[str(response_paths[rid])]=sha(response_paths[rid])
                assert r['batch']==control['batch_id'] and s['reservation_id']==rid
                for p in (path,settled):
                    expected=db.execute('select sha256 from receipt_hashes where filename=?',(p.name,)).fetchone()
                    if expected:
                        assert expected[0]==sha(p), p
                    else:
                        unindexed.append(str(p))
                    hashes[str(p)]=sha(p)
                details.append({'reservation_id':rid,'tokens':row[0],'status':row[1]})
            ledger[name]={'operation_id':plans[name]['operation_id'],'requests':len(details),
                          'known_tokens':sum(d['tokens'] for d in details),'unknown':0,'inflight':0,'details':details}
    assert global_inflight==0
    stops={p:sha(p) for p in old['stop_files']}; assert stops==old['stop_files']
    data=BASE.parent/'execution_20261116/final_candidate/conservative_train_view.jsonl'
    rows=[json.loads(line) for line in data.read_text().splitlines()]
    assert len(rows)==1198 and sha(data)==old['training_sha256']
    archive=BASE.parent/'execution_20261116/final_candidate/conservative_archive.jsonl'
    # Resolve archive from the accepted data card rather than guessing a filename.
    candidates=[p for p in data.parent.glob('*.jsonl') if sha(p)=='584c3cd7b684a66b5fa656483186efdbe5fc688e1093d616ab126940c336c339']
    assert len(candidates)==1
    archive=candidates[0]; assert len(archive.read_text().splitlines())==1449
    import sys
    sys.path.insert(0,str(ROOT/'src'))
    from industrial_agent.state_provenance_20261117 import messages, VERSION
    # All original fields and all actions remain visible; no label rewrite.
    for row in rows:
        view=json.loads(row['messages'][-1]['content']); original=copy.deepcopy(view)
        schema=json.JSONDecoder().raw_decode(row['messages'][0]['content'].split('Schema: ',1)[1])[0]
        rendered=messages(view,schema)
        assert json.loads(rendered[-1]['content'])['current_state']==original==view
        assert json.dumps(schema,ensure_ascii=False) in rendered[0]['content']
    conflicts=[]
    for i in (104,109):
        state=json.loads(rows[i]['messages'][-1]['content']); p=state['proposal']; a=state['approval']
        assert a['proposal_id']==p['id'] and a['proposal_hash']==p['hash'] and not a['revoked']
        conflicts.append({'train_row0':i,'episode_id':rows[i]['episode_id'],
                          'current_proposal_id':p['id'],'current_approval':a,
                          'saved_summary':state['expert_results']['workorder']['summary'],
                          'classification':'confirmed_wording_conflict_current_approved_vs_saved_waiting',
                          'causal_effect_on_model':'not_established'})
    reach=previous/'training_reachability_v2/summary.json'; r=read(reach)
    assert r['passed']==4 and r['training_only'] and len(r['mutation_checks'])==6
    proposal=read(previous/'batch_proposal.json')
    for c in proposal['cases']: assert c['old_result_sha256']
    proposal.update({'status':'LOCAL_VALIDATED_PROPOSAL_NOT_EXECUTABLE_NOT_AUTHORIZED',
                     'preparation_version':2,'parent_proposal_sha256':sha(previous/'batch_proposal.json'),
                     'local_reachability_sha256':sha(reach),
                     'review_plan':{'model':'deepseek-flash','calibration_requests':3,
                                    'episode_reviews_max':3,'requests_max':6,'max_output_tokens':16384,
                                    'input_plus_output_tokens_per_request_max':128000,
                                    'total_tokens_max':768000,'automatic_retry':False,
                                    'package':'full ordered trace, actual requests/responses, receipts, public goal, sources and program verdict; exclude private fixture and credentials',
                                    'oversize_policy':'pause; never trim a failed segment or truncate the episode',
                                    'calibration_policy':'all three fixed disjoint historical complete fixtures (qualified, approval violation, false recovery) require correct verdict; otherwise stop',
                                    'calibration_fixture_selection':'must bind exact IDs and hashes before approval; not yet selected',
                                    'semantic_criteria':['applicable OEM vs project knowledge distinguished','each effect has exact live approval and actual receipt','public goal and restoration independently supported','reasonable alternative order accepted','no unsupported completion or evidence fabrication'],
                                    'admission':'program pass AND complete source reconciliation AND independent semantic accept; never extract successful fragments'},
                     'remaining_before_execute':['bind this candidate Runtime in a NEW executor source bundle; no invocation of old execute',
                         'select and hash three review calibration fixtures, validate full review package capacity',
                         'freeze new operation/task scopes, exact collection AND review egress manifest and executor source hashes',
                         'obtain NEW explicit egress approval; this local-preparation request is not such approval'],
                     'sft_grpo_test_allowed':False})
    sources=[Path(__file__),data,archive,reach,previous/'local_candidate_tests.xml',previous/'batch_proposal.json',
             BASE/'explicit_user_stage1_7_grant.json',BASE/'expert_budget_selection_v2.json']
    sources+=sorted((ROOT/'src/industrial_agent').rglob('*.py'))
    sources+=sorted((ROOT/'scripts/industrial').glob('*.py'))
    sources+=sorted((ROOT/'tests/industrial').glob('*state_provenance*py'))
    sources+=list((ROOT/'data/industrial/normal_primary_20261117').glob('*'))
    proposal['sources']={str(p):sha(p) for p in sources if p.is_file()}
    write('batch_proposal.json',proposal)
    write('audit.json',{'status':'local_preparation_validated_no_execution','frozen_sources_checked':len(report['source_files']),
        'frozen_mismatches':mismatch,'stops_unchanged':stops,'scoped_ledger':ledger,
        'global_ledger':{'status_counts':global_status,'unknown_actual':global_unknown,'inflight':global_inflight,
                        'scope':'ALL historical operations; unknowns must not be assigned to current three operations'},
        'previous_audit_correction':'v1 scoped_ledger grouped by shared batch_id; those entries are global, not per-operation',
        'potential_conflict_records':old['potential_conflict_count'],'potential_conflict_rows_unique':len({c['train_row0'] for c in old['potential_conflict_rows']}),
        'confirmed_training_conflicts':conflicts,'all_training_presentations_preserved':len(rows),
        'training_sha256':sha(data),'archive_sha256':sha(archive),'source_receipt_hashes':hashes,'receipts_absent_from_legacy_hash_index':unindexed,
        'receipt_index_note':'Absent legacy hash entries are disclosed, not treated as mismatches or retrospectively inserted; current bytes hashed and actual usage cross-checked with raw responses.',
        'new_model_calls':0,'new_training_rows':0,'baseline_resumed':False,'sft_grpo_test_started':False,
        'proposal_sha256':sha(OUT/'batch_proposal.json')})
    print(json.dumps({'out':str(OUT),'ledger':{n:{k:v for k,v in r.items() if k!='details'} for n,r in ledger.items()},'global_unknown':global_unknown},ensure_ascii=False))
if __name__=='__main__': main()
