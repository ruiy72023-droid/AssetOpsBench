"""Freeze one tested expert setting after exact independent semantic review."""
import json,sys,copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'scripts/industrial')]
from local_4b_identity import sha
import yaml
BASE=ROOT/'artifacts/industrial/normal_primary_20261117';OUT=BASE/'expert_budget_comparison'
def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def main():
    plan=read(OUT/'plan.json');report=read(OUT/'report.json');assert report['status']=='completed' and len(report['results'])==6
    audit=read(OUT/'receipt_source_audit.json');assert audit['status']=='passed' and audit['requests']==6 and audit['unknown_usage']==audit['inflight']==0
    rule=read(OUT/'selection_rule_before_semantic_review.json');review=read(OUT/'deepseek_review_v2/semantic_summary.json');assert review['status']=='independent_semantic_review_completed'
    assert read(OUT/'deepseek_review_v2/receipt_source_audit.json')['status']=='passed'
    mapping=read(OUT/'semantic_package_v2/candidate_index.json');by_row={r['row']:r for r in review['judgments']};judgments={(r['role'],r['variant']):by_row[r['row']] for r in mapping};counts={};eligible=[]
    for variant in ['cap16384_max','cap8192_low']:
        results=[r for r in report['results'] if r['variant']==variant];assert len(results)==3
        ok=all(r['shape']['complete'] and r['shape']['schema_valid'] and judgments[(r['role'],variant)]['verdict']=='acceptable' for r in results)
        counts[variant]={'replies':3,'acceptable':sum(judgments[(r['role'],variant)]['verdict']=='acceptable' for r in results),'output_tokens':sum(r['usage']['completion_tokens'] for r in results),'seconds':sum(r['seconds'] for r in results),'eligible':ok}
        if ok:eligible.append(variant)
    if not eligible:write(OUT/'selection_blocked.json',{'status':'neither_candidate_qualified','counts':counts,'no_automatic_extra_probes':True});raise ValueError('No semantically qualified expert candidate')
    selected=eligible[0];cap,effort=(16384,'max') if selected=='cap16384_max' else (8192,'low')
    prior=ROOT/'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml';budget=yaml.safe_load(prior.read_text());new=copy.deepcopy(budget);new['generation']['expert_max_new_tokens']=cap
    target=ROOT/'configs/industrial'/('normal_expert_'+selected+'_20261117.yaml')
    with target.open('x') as f:yaml.safe_dump(new,f,sort_keys=False,allow_unicode=True)
    normalized=copy.deepcopy(new);normalized['generation']['expert_max_new_tokens']=budget['generation']['expert_max_new_tokens'];assert normalized==budget
    sources=[OUT/'plan.json',OUT/'report.json',OUT/'receipt_source_audit.json',OUT/'selection_rule_before_semantic_review.json',OUT/'deepseek_review_v2/semantic_summary.json',OUT/'deepseek_review_v2/receipt_source_audit.json',OUT/'semantic_package_v2/candidate_index.json',OUT/'deepseek_review_v2/explicit_review_grant.json',OUT/'calibration_v1_disposition.json',prior,target,Path(__file__).resolve(),ROOT/'scripts/industrial/run_glm_accounting_only_20261114.py']
    write(BASE/'expert_budget_selection.json',{'status':'accepted_for_limited_normal_baseline','selected':selected,'expert_model':'glm-5.3-flash','expert_max_tokens':cap,'expert_generation':{'thinking':{'type':'enabled'},'reasoning_effort':effort},'budget_path':str(target),'budget_sha256':sha(target),'counts':counts,'selection_rule':rule,'reference_truncations_preserved':2,'no_dev9_result_used_for_selection':True,'complete_episode_success_claimed':False,'sample_limit':'Three fixed development expert decision inputs, each variant once; supports a limited new protocol, not broad expert reliability.','sft_started':False,'files':{str(p):sha(p) for p in sources}})
    print({'selected':selected,'cap':cap,'effort':effort,'counts':counts,'no_sft':True})
if __name__=='__main__':main()
