"""Choose presentation using independent development judgments; confirm, never tune on dev tasks."""
import json,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'artifacts/industrial/normal_primary_20261117'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    semantic_path=OUT/'prompt_semantic_review/semantic_summary.json';semantic=json.loads(semantic_path.read_text());source=json.loads((OUT/'prompt_semantic_source/row_mapping.json').read_text());local=json.loads((OUT/'prompt_diagnostic_v2/summary.json').read_text());by=semantic['by_variant'];assert semantic['status']=='independent_semantic_review_completed'
    assert (OUT/'semantic_selection_rule_before_review.json').exists()
    choices=['chinese','chinese_examples','chinese_facts_examples']
    tokens={v:sum(r['usage']['total_tokens'] for r in local['results'] if r['split']=='development' and r['variant']==v) for v in choices}
    candidate=max(choices,key=lambda v:(by['development:'+v]['acceptable'],-by['development:'+v]['error'],local['development_counts'][v]['schema_valid'],-tokens[v]))
    confirmed=local['candidate'];confirmation_valid=candidate==confirmed
    # Never manufacture confirmation for a different semantic winner. If the independently
    # selected winner differs from the candidate fixed before confirmation, retain original.
    dev=by['development:'+candidate];original=by['development:original']
    adopt=False;reason='confirmation candidate differs; no automatic extra confirmation or tuning'
    if confirmation_valid:
        c=by['confirmation:'+candidate];o=by['confirmation:original']
        adopt=(dev['acceptable']>=original['acceptable'] and dev['error']<=original['error'] and c['acceptable']>=o['acceptable'] and c['error']<=o['error'])
        reason='Independent semantic reasonableness does not regress on development or predeclared confirmation; absolute limitations remain disclosed.' if adopt else 'No confirmed semantic non-regression; retain original.'
    selected=candidate if adopt else 'original'
    result={'status':'frozen_development_selection_after_semantic_review','selected_prompt':selected,'semantic_development_winner':candidate,'predeclared_confirmation_candidate':confirmed,'confirmation_matches_semantic_winner':confirmation_valid,'adopted':adopt,'reason':reason,'semantic_counts':by,'strict_label_counts':{'development':local['development_counts'],'confirmation':local['confirmation_counts']},'strict_label_agreement_is_primary_metric':False,'proof_of_episode_success':False,'base_weights_changed':False,'expert_models_changed':False,'runtime_guards_changed':False,'state_input_policy':'All original state values preserved; optional factual index is source-derived, never supplies next action.','source_files':{str(p):sha(p) for p in [semantic_path,OUT/'prompt_diagnostic_v2/summary.json',OUT/'semantic_selection_rule_before_review.json',ROOT/'src/industrial_agent/normal_prompt_20261117.py']}}
    p=OUT/'prompt_selection.json'
    with p.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:result[k] for k in ['status','selected_prompt','adopted','reason']},ensure_ascii=False))
if __name__=='__main__':main()
