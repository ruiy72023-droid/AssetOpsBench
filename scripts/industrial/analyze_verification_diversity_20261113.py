"""Conservative, auditable repetition analysis; original labels are never changed."""
import argparse,collections,copy,hashlib,json,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def fingerprint(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def decision_state(row):
    view=json.loads(row['messages'][-1]['content']);action=json.loads(row['completion']);oid=action.get('operation_id')
    # Preserve all visible business/approval/evidence/feedback state. Strip only
    # bookkeeping, transcript repetition and documented query-count saturation.
    state=copy.deepcopy(view)
    for k in ['state_version','budget','messages']:state.pop(k,None)
    counts=state.get('verification_query_counts',{});limit=state.get('verification_query_limit')
    if isinstance(counts,dict) and type(limit) is int:
        state['verification_query_counts']={k:min(v,limit+1) if type(v) is int else v for k,v in counts.items()}
    return state,action,oid

def analyze(data,out,mode="strict"):
    out.mkdir(parents=True,exist_ok=False);rows=[json.loads(x) for x in data.read_text().splitlines()]
    assert len(rows)==1190
    originals={r['sample_hash']:i+1 for i,r in enumerate(rows)};assert len(originals)==len(rows)
    per_episode=collections.defaultdict(list);groups=collections.defaultdict(lambda:collections.Counter());trace_refs={}
    import sys;sys.path.insert(0,str(ROOT/'src'))
    from industrial_agent.source_evidence import resolve_trace
    for i,row in enumerate(rows,1):
        state,action,oid=decision_state(row)
        if mode=='counter_phase' and action['action']=='verify_operation':
            counts=state.get('verification_query_counts',{});count=counts.get(oid);limit=state.get('verification_query_limit')
            if type(count) is int and type(limit) is int:
                # Preserve original input and counter value in the row; only
                # diagnostic grouping projects this counter to a policy phase.
                counts.pop(oid,None)
                state['target_verification_count_phase']='initial' if count==0 else 'early' if count<=2 else 'below_limit' if count<limit else 'at_limit' if count==limit else 'over_limit'
        per_episode[row['episode_id']].append((i,row,state,action,oid))
        groups[row['group']][action['action']]+=1
        if row['source_trace'] not in trace_refs:
            original=Path(row['source_trace'])
            if original.is_relative_to('/opt/industrial-runtime/runs'):p=resolve_trace(original)
            else:
                p=original.resolve();assert p.is_relative_to(ROOT/'artifacts/industrial') and p.is_file() and not original.is_symlink()
                evidence_index={e['original_source_trace']:e for e in map(json.loads,(data.parent/'evidence_index.jsonl').read_text().splitlines())}
                assert evidence_index[str(original)]['source_trace_sha256']==sha(p)
            trace_refs[row['source_trace']]={'resolved_path':str(p),'sha256':sha(p)}
    blocks=[];annotations={};strict_duplicates=0
    for episode,items in per_episode.items():
        current=[];last=None
        def finish():
            if not current:return
            ids=[t[0] for t in current];k=len(ids);representatives=sorted(set([ids[0],ids[len(ids)//2],ids[-1]]))
            b={'episode_id':episode,'group':current[0][1]['group'],'operation_id':current[0][4],
               'rows_1based':ids,'row_count':k,'business_state_signature':last,
               'representative_rows_1based':representatives,'preserve_first_and_last':True,
               'status':'candidate_equivalence_requires_semantic_review' if k>1 else 'unique_visible_business_state'}
            blocks.append(b)
            for i,row,*_ in current:
                annotations[i]={'row_1based':i,'sample_hash':row['sample_hash'],'group':row['group'],'episode_id':episode,
                    'weight_candidate':min(1.,(3 if mode=='counter_phase' else 1)/k),'repetition_block':len(blocks),'keep_in_diagnostic_representative_view':i in representatives,
                    'reason':('same visible business state within query policy phase; count differs' if mode=='counter_phase' else 'same complete business view except bookkeeping and saturated query counter') if k>1 else 'unique_or_transition_state'}
        for item in items:
            i,row,state,action,oid=item
            if action['action']!='verify_operation':finish();current=[];last=None;continue
            signature=fingerprint({'state':state,'action':{k:v for k,v in action.items() if k not in ['state_version','instruction']}})
            if signature!=last:finish();current=[]
            current.append(item);last=signature
        finish()
    representative=[];weights=[]
    for i,row in enumerate(rows,1):
        a=annotations.get(i,{'row_1based':i,'sample_hash':row['sample_hash'],'group':row['group'],'episode_id':row['episode_id'],
            'weight_candidate':1.,'repetition_block':None,'keep_in_diagnostic_representative_view':True,'reason':'nonverification_action_preserved'})
        weights.append(a)
        if a['keep_in_diagnostic_representative_view']:representative.append(row)
    for name,value in [('verification_blocks.json',blocks),('sampling_weights_candidate.json',weights)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    (out/'representative_candidate.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in representative))
    report={'status':'analysis_and_unaccepted_sampling_candidates_only','source_data':str(data),'source_sha256':sha(data),'original_rows':len(rows),
        'analysis_mode':mode,'episodes':len(per_episode),'verification_rows':len(annotations),'repeat_blocks':sum(b['row_count']>1 for b in blocks),
        'rows_in_repeat_blocks':sum(b['row_count'] for b in blocks if b['row_count']>1),
        'representative_candidate_rows':len(representative),'candidate_removed_rows':len(rows)-len(representative),
        'verification_effective_weight':sum(a['weight_candidate'] for a in weights if a['repetition_block'] is not None),
        'group_actions':{g:dict(c) for g,c in groups.items()},'source_trace_registry':trace_refs,
        'preservation':['all non-verification actions','first and last decision at each business-state/query-threshold transition','first/middle/last of repeated blocks','original messages/completion/sample hashes unchanged','all source traces retained'],
        'limitations':['Counter-phase blocks describe behavioral recurrence, not identical model inputs or permission to skip query limits.' if mode=='counter_phase' else 'Signature is a conservative candidate equivalence, not a semantic correctness certificate.','No row is deleted from the accepted 1190 baseline.','Weights are metadata candidates; native Verl does not consume this file automatically.','Representative candidate is not accepted for SFT until review and exact-file format audit.'],
        'accepted_for_sft':False,'train_dev_test_changed':False,'files':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['verification_rows','repeat_blocks','rows_in_repeat_blocks','representative_candidate_rows','candidate_removed_rows','verification_effective_weight']}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',default=str(ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'));p.add_argument('--output',required=True);p.add_argument('--mode',choices=['strict','counter_phase'],default='strict');a=p.parse_args();analyze(Path(a.data).resolve(),Path(a.output).resolve(),a.mode)
