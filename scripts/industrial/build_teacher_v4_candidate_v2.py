"""Build a byte-preserving candidate excluding the unresolved row803.

No teacher relabeling, API calls, training, source mutation, or acceptance.
"""
import collections,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PARENT=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105'
ORIGIN=ROOT/'artifacts/industrial/shared_teacher_v4_20261105/sft_data/train.jsonl'
ADJ=ROOT/'artifacts/industrial/delegate_80k_20261109'
SOURCE_AUDIT=ROOT/'artifacts/industrial/v4_audit_20261105/semantic_adjudication_v1_20261105'
OUT=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109'
sha=lambda b:hashlib.sha256(b).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def main():
    parent_raw=(PARENT/'sft_data/train.jsonl').read_bytes();origin_raw=ORIGIN.read_bytes();parent_sha=sha(parent_raw);origin_sha=sha(origin_raw)
    assert parent_sha=='de064ce4cf40955b6dd8bc924f8a38a1c088aef8527e05fd30048527091304af' and origin_sha=='42985cf57f680b6542d57fd890aa28d7a2ccf2bff35905445ffae9db049ea41b'
    prior_inv=read(ADJ/'final_inventory.json');evidence=ADJ/'row803_source_adjudication.json';assert sha(evidence.read_bytes())==prior_inv[str(evidence.relative_to(ROOT))];e=read(evidence);assert e['candidate_row']==803 and e['source_row']==890 and e['disposition']=='hold_source_adjudication_no_remote_reask'
    parent_lines=parent_raw.splitlines(keepends=True);origin_lines=origin_raw.splitlines(keepends=True);parent_rows=[json.loads(x) for x in parent_lines];assert len(parent_rows)==1258 and len(origin_lines)==1354
    row=parent_rows[803];trace=Path(row['source_trace']);trace_data=trace.read_bytes();trace_lines=trace_data.splitlines();assert sha(trace_data)==e['source_trace_sha256'] and all(sha(trace_lines[x['line']-1])==x['sha256'] for x in e['evidence_lines'])
    nodes=[json.loads(x) for x in trace_lines];assert nodes[327]['messages']==row['messages'] and nodes[329]['action']==json.loads(row['completion']);assert nodes[344]['result']['proposal']['hash']==nodes[420]['result']['proposal']['hash']
    state=json.loads(nodes[349]['messages'][-1]['content']);q=nodes[344]['result']['proposal'];post=next(x for x in state['plan_nodes'] if x.get('proposal_hash')==q['hash']);assert post['status']=='stale' and post['invalidation_reason']=='parent_still_stale' and nodes[351]['action']['action']=='delegate_knowledge'
    parent_map=read(PARENT/'row_provenance_and_exclusions.json');assert len(parent_map)==1354;selected=next(x for x in parent_map if x.get('candidate_row_0based')==803);assert selected['source_row_0based']==890 and selected['sample_hash']==row['sample_hash']
    OUT.mkdir(parents=True,exist_ok=False);(OUT/'sft_data').mkdir();data=b''.join(x for j,x in enumerate(parent_lines) if j!=803);(OUT/'sft_data/train.jsonl').write_bytes(data);candidate_sha=sha(data);kept=[x for j,x in enumerate(parent_rows) if j!=803];assert len(kept)==1257
    result=[]
    for source in parent_map:
        item=dict(source);idx=item.pop('candidate_row_0based',None)
        if idx is not None:
            item['parent_candidate_row_0based']=idx
            if idx==803:item.update(disposition='excluded',classification='uncertain_source_dependency_holdout',kind='stale_dependency_repeat',reason='First proposed close action had stale parent; later knowledge refresh preceded re-proposing the same proposal; proven redundant work, label correctness unresolved; conservative holdout.',adjudication_evidence=str(evidence.relative_to(ROOT)))
            else:item['candidate_row_0based']=idx-(idx>803)
        result.append(item)
    assert sum(x['disposition']=='excluded' for x in result)==97
    groups=collections.Counter(r['group'] for r in kept);episodes={r['episode_id'] for r in kept};oldgroups={r['group'] for r in parent_rows};assert set(groups)==oldgroups and len(episodes)==122
    card={'status':'candidate_pending_semantic_sampling_and_overall_acceptance','split':'train','source_data':str(ORIGIN.relative_to(ROOT)),'source_data_sha256':origin_sha,'parent_candidate':str((PARENT/'sft_data/train.jsonl').relative_to(ROOT)),'parent_data_sha256':parent_sha,'data_sha256':candidate_sha,'decision_count':len(kept),'excluded_decision_count':97,'verified_episode_count':len(episodes),'row_counts_by_group':dict(groups),'episode_counts_by_group':{g:len({r['episode_id'] for r in kept if r['group']==g}) for g in sorted(groups)},'missing_groups':sorted(oldgroups-set(groups)),'original_bytes_preserved_per_retained_line':True,'counterfactual_labels_added':False,'accepted_for_training':False,'additional_exclusion':{'parent_row_0based':803,'source_row_0based':890,'sample_hash':row['sample_hash'],'classification':'uncertain_source_dependency_holdout','proof':str(evidence.relative_to(ROOT))},'limitations':['One source-uncertain row is held out without asserting its label is definitively wrong.','Replacement semantic sample is pending.','Program audits and all formal training gates are separate.']}
    write(OUT/'sft_data/data_card.json',card);write(OUT/'row_provenance_and_exclusions.json',result)
    parent_manifest=read(PARENT/'sampling_manifest_candidate.json');reviewed=set()
    for item in read(SOURCE_AUDIT/'reviewed_source_reports.json'):
        raw=(ROOT/item['path']).read_bytes();assert sha(raw)==item['sha256'];reviewed.update(json.loads(raw)['rows'])
    source_by_parent={x['parent_candidate_row_0based']:x['source_row_0based'] for x in result if 'parent_candidate_row_0based' in x};seed='industrial-v4-group-sample-v1-20261105';rank=lambda idx:sha(json.dumps([seed,origin_sha,parent_rows[idx]['sample_hash'],source_by_parent[idx]],sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
    chosen=[];seen=set()
    for idx in sorted((j for j,r in enumerate(parent_rows) if r['group']==row['group'] and j!=803),key=lambda j:(source_by_parent[j] in reviewed,rank(j))):
        episode=parent_rows[idx]['episode_id']
        if episode in seen:continue
        seen.add(episode);chosen.append(idx)
        if len(chosen)==3:break
    assert chosen==[1013,984,874],chosen
    samples=[]
    for s in parent_manifest['samples']:
        if s['group']==row['group']:continue
        x=dict(s);old=x['candidate_row_0based'];assert old!=803;x['parent_candidate_row_0based']=old;x['candidate_row_0based']=old-(old>803);x['review_status']='historical_existing_evidence_requires_provenance_reconciliation';samples.append(x)
    for idx in chosen:
        source_idx=source_by_parent[idx];old=next((x for x in parent_manifest['samples'] if x['candidate_row_0based']==idx),None);samples.append({'group':row['group'],'row_0based':source_idx,'source_row_0based':source_idx,'candidate_row_0based':idx-(idx>803),'parent_candidate_row_0based':idx,'episode_id':parent_rows[idx]['episode_id'],'sample_hash':parent_rows[idx]['sample_hash'],'rank_sha256':rank(idx),'reason':'existing_selected_sample' if old else 'deterministic_replacement_after_holdout','requires_new_judge_call':False if old else source_idx not in reviewed,'review_status':'historical_existing_evidence_requires_provenance_reconciliation' if old else 'pending_independent_semantic_review'})
    assert len(samples)==27 and all(sum(x['group']==g for x in samples)==3 for g in groups)
    write(OUT/'sampling_manifest_candidate_v2.json',{'seed':seed,'source_data_sha256':origin_sha,'parent_candidate_sha256':parent_sha,'candidate_data_sha256':candidate_sha,'selection_rule':'Preserve other groups; rerun original reviewed-first/rank and distinct-episode rule in the affected group after excluding 803.','removed_sample_parent_row':803,'replacement_parent_row':874,'replacement_source_row':962,'replacement_candidate_row':873,'replacement_semantic_review_pending':True,'samples':samples,'paid_api_calls':0,'candidate_accepted':False})
    print(json.dumps({'status':'built_not_accepted','data_sha256':candidate_sha,'rows':len(kept),'episodes':len(episodes),'groups':len(groups),'excluded':97,'replacement_pending_row':873},ensure_ascii=False))
if __name__=='__main__':main()
