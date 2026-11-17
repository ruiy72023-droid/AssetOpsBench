"""Append only complete source-audited independently accepted normal episodes. No training."""
import collections,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'artifacts/industrial/execution_20261116/final_candidate';OUT=ROOT/'artifacts/industrial/normal_primary_20261117/final_candidate'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text())
def write(p,x):
    with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def main():
    teacher=ROOT/'artifacts/industrial/normal_primary_20261117/teacher3';source=teacher/'post_batch_local_review';plan=read(source/'review_plan_NOT_AUTHORIZED.json');candidates=[json.loads(s) for s in (source/'train_candidate_not_admitted.jsonl').read_text().splitlines()]
    assert len(candidates)==plan['rows'];verdicts={};review=None
    if plan['rows']:
        review=read(teacher/'deepseek_exact_review/semantic_summary.json');assert review['status']=='independent_semantic_review_completed';verdicts={r['row']:r for r in review['judgments']};assert set(verdicts)==set(range(len(candidates)))
    for p,h in plan['source_files'].items():assert sha(Path(p))==h,p
    eligible=[];decisions=[]
    for e in plan['episodes']:
        bad=[verdicts[i] for i in e['rows_0based'] if verdicts[i]['verdict']!='acceptable'];decisions.append({**e,'eligible':not bad,'disputed_rows':bad})
        if not bad:eligible.extend(candidates[i] for i in e['rows_0based'])
    assert all(r['split']=='train' for r in eligible)
    assert len({r['sample_hash'] for r in eligible})==len(eligible)
    OUT.mkdir(parents=True,exist_ok=False)
    for name in ['train.jsonl','conservative_train_view.jsonl']:
        raw=(BASE/name).read_bytes();extra=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in eligible).encode();(OUT/name).write_bytes(raw+extra);assert (OUT/name).read_bytes().startswith(raw)
    oldmap=[json.loads(s) for s in (BASE/'row_decisions.jsonl').read_text().splitlines()];mapping=list(oldmap);first_archive=len(oldmap);first_view=len((BASE/'conservative_train_view.jsonl').read_bytes().splitlines())
    for i,r in enumerate(eligible,1):mapping.append({'canonical_row_1based':first_archive+i,'view_row_1based':first_view+i,'decision':'retain','sample_hash':r['sample_hash'],'episode_id':r['episode_id'],'reason':'new complete source-audited independently acceptable open-ended normal episode; raw teacher completion preserved'})
    (OUT/'row_decisions.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in mapping))
    index=[json.loads(s) for s in (source/'row_sources.jsonl').read_text().splitlines()];(OUT/'new_row_sources.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in index))
    by_hash={r['sample_hash']:r for r in index};oldindex=[json.loads(s) for s in (BASE/'evidence_index.jsonl').read_text().splitlines()]
    fullindex=oldindex+[{'canonical_row_1based':first_archive+i,'selected_training_row_1based':first_view+i,'sample_hash':r['sample_hash'],'origin':'normal_open_ended_teacher_20261117','source':by_hash[r['sample_hash']],'source_trace':r['source_trace'],'input_output_modified':False} for i,r in enumerate(eligible,1)]
    assert len(fullindex)==first_archive+len(eligible)
    (OUT/'evidence_index.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in fullindex))
    write(OUT/'episode_admission.json',{'accepted':decisions,'held_execution_episodes':plan['held_episodes'],'raw_teacher_text_preserved':True,'no_partial_episode_admission':True})
    archive=[json.loads(s) for s in (OUT/'train.jsonl').read_text().splitlines()];view=[json.loads(s) for s in (OUT/'conservative_train_view.jsonl').read_text().splitlines()]
    card={'status':'frozen_normal_supplement_view_pending_exact_file_checks','canonical':{'path':str(OUT/'train.jsonl'),'rows':len(archive),'sha256':sha(OUT/'train.jsonl')},'offline_training_view':{'path':str(OUT/'conservative_train_view.jsonl'),'rows':len(view),'sha256':sha(OUT/'conservative_train_view.jsonl')},'episodes':len({r['episode_id'] for r in view}),'new_rows':len(eligible),'new_episodes':len({r['episode_id'] for r in eligible}),'view_family_distribution':dict(collections.Counter(r['group'] for r in view)),'old251_exclusions_retained':True,'historical_disputes_retained':True,'prior_data_card':{'path':str(BASE/'data_card.json'),'sha256':sha(BASE/'data_card.json')},'new_review_plan':str(source/'review_plan_NOT_AUTHORIZED.json'),'new_review_summary':str(teacher/'deepseek_exact_review/semantic_summary.json') if review else None,'raw_completion_export_policy':'Exact original teacher text, no Pydantic default-null insertion. Historical1198 targets unchanged.','coverage_limit':'Three new predeclared open-ended train episodes were attempted once; only accepted complete episodes appended. Any rejected/failed mechanisms remain gaps. One asset, same mechanisms as dev; no unseen-mechanism generalization.','sft_accepted':False,'sft_started':False,'baseline_evaluation_data_added_to_training':False}
    write(OUT/'data_card.json',card)
    files={str(p):sha(p) for p in [OUT/'train.jsonl',OUT/'conservative_train_view.jsonl',OUT/'row_decisions.jsonl',OUT/'new_row_sources.jsonl',OUT/'evidence_index.jsonl',OUT/'episode_admission.json',source/'review_plan_NOT_AUTHORIZED.json',BASE/'exact_final_file_readiness.json']}
    if review:files[str(teacher/'deepseek_exact_review/semantic_summary.json')]=sha(teacher/'deepseek_exact_review/semantic_summary.json')
    write(OUT/'evidence_registry.json',{'files':files,'old_evidence_registry':{'path':str(BASE/'evidence_registry.json'),'sha256':sha(BASE/'evidence_registry.json')}})
    print(json.dumps({k:card[k] for k in ['status','episodes','new_rows','new_episodes']},ensure_ascii=False))
if __name__=='__main__':main()
