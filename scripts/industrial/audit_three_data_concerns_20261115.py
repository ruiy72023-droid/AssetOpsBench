"""Compare baseline1190 with final1283; observation only, no sampling/API calls."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
OUT=B/'three_data_concerns_audit_20261115'


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())


def census(path):
    rows=[json.loads(s) for s in path.read_text().splitlines()]
    verifies=[];authorization=defaultdict(list);recipes={};seen={};repeat=Counter();per_op=defaultdict(Counter)
    for i,r in enumerate(rows,1):
        a=json.loads(r['completion']);s=json.loads(r['messages'][-1]['content'])
        p=s.get('approved_plan') or {};g=s.get('plan_approval') or {}
        if p:
            k='pending' if not g else 'revoked' if g.get('revoked') else 'mismatched' if g.get('plan_hash')!=p['hash'] else 'approved'
            authorization[k].append({'row':i,'episode_id':r['episode_id'],'action':a['action']})
        if a.get('workorder_intent')=='execute_control_plan':
            key=json.dumps(p['steps'],sort_keys=True)
            d=recipes.setdefault(key,{'steps':p['steps'],'rows':[],'episode_ids':set()})
            d['rows'].append(i);d['episode_ids'].add(r['episode_id'])
        if a['action']!='verify_operation':continue
        verifies.append({'row':i,'group':r['group'],'episode_id':r['episode_id'],'operation_id':a['operation_id']})
        key=(r['episode_id'],a['operation_id']);per_op[r['group']][key]+=1
        detail=next((o for o in s.get('operation_details',[]) if o['operation_id']==a['operation_id']),{})
        projection={'status':s.get('operations',{}).get(a['operation_id']),'receipt':detail.get('receipt'),
                    'verification_evidence':detail.get('verification_evidence'),'business_versions':s.get('business_versions')}
        if key in seen:
            repeat[(r['group'],'same_op')]+=1
            if seen[key]==projection:repeat[(r['group'],'same_snapshot')]+=1
        seen[key]=projection
    for d in recipes.values():d['episode_ids']=sorted(d['episode_ids'])
    unresolved=sum(r['group']=='v2_unresolved' for r in verifies)
    return {'data_sha256':sha(path),'rows':len(rows),'verify_decisions':len(verifies),
      'verify_fraction':len(verifies)/len(rows),'verify_by_group':dict(Counter(r['group'] for r in verifies)),
      'unresolved_verify_fraction_of_all_verify':unresolved/len(verifies),
      'authorization_counts':{k:len(v) for k,v in authorization.items()},
      'mismatched_samples':authorization['mismatched'],
      'execution_delegations':sum(len(d['rows']) for d in recipes.values()),
      'requested_plan_variants':list(recipes.values()),
      'repeat_candidates_by_group':{g:{'verify_rows':sum(c.values()),'episodes':len({k[0] for k in c}),
        'operations':len(c),'verify_count_per_operation_histogram':dict(Counter(c.values())),
        'repeat_same_operation':repeat[(g,'same_op')],
        'same_operation_status_receipt_verification_business_versions':repeat[(g,'same_snapshot')]}
        for g,c in per_op.items()},
      'repeat_projection_limit':'Candidate redundancy only: excludes query counters, time, waits and scheduler state. Unchanged operation snapshot alone does not prove a query redundant or removable.'}


def main():
    OUT.mkdir(exist_ok=False)
    baseline=ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    current=B/'scope_v2_final_candidate_20261114/train.jsonl'
    old,new=census(baseline),census(current)
    assert old['verify_decisions']==392 and new['verify_decisions']==401
    assert old['authorization_counts']['mismatched']==new['authorization_counts']['mismatched']==1
    manifest=read(B/'scope_v2_final_candidate_20261114/manifest.json')
    task_by_episode={e['run_id']:e['task_id'] for e in manifest['episodes']}
    failed_request_episode=next(e['run_id'] for e in manifest['episodes'] if e['task_id']=='short_train_29')
    verdict=read(B/'scope_v2_fee_waiver_20261114/teacher_once/case_05/verdict.json')
    assert verdict['score']['success'] and not any(verdict['score'].get('effect_counts',{}).values())
    for recipe in new['requested_plan_variants']:
        recipe['new_task_ids']=sorted({task_by_episode[e] for e in recipe['episode_ids'] if e in task_by_episode})
        recipe['actual_control_effect_demonstrated']=failed_request_episode not in recipe['episode_ids']
    result={'status':'three_concerns_not_fully_resolved','baseline':old,'current':new,
      'actual_effect_plan_variants':sum(r['actual_control_effect_demonstrated'] for r in new['requested_plan_variants']),
      'requested_plan_variants':len(new['requested_plan_variants']),
      'findings':{'verification_concentration':'Unresolved348 unchanged, current348/401=86.8%; no sampling weights activated and no training/evaluation test of query bias.',
        'mismatch_boundary':'Still one visible row in one original episode. New mismatch04 failed and was excluded; revocation/reapproval03 is a different useful boundary.',
        'control_diversity':'14 to22 coordinator delegations, three to six requested recipes, five with actual effect demonstrations. New delayed setpoint11 has four delegations but only one episode. Single-stop recipe is a verified-rejected/no-effect counterexample, not a successful executed plan.',
        'causal_outcomes':'New setpoint-only full restoration, persistent obstruction and partial-cleaning non-restoration are demonstrated. Combined restoration24 remains failed; low-supply cause remains uncollected.'},
      'next_priorities':['Decide trajectory/operation-aware sampling on repeated queries, preserving first uncertainty, changed evidence, wait/retry and terminal handoff transitions; keep full archive.',
        'Freeze minimum missing approval mechanisms: parameter/target mismatch, missing required step, changed order; prefer unmeasured mechanisms over rerunning failed04.',
        'Add independently different required control structure and recovery causes only after eligibility/source contracts are frozen; do not count repeated delayed delegations or parameter-only variants as independent mechanisms.',
        'Evaluate learned bias and boundary reliability later under same frozen comparison protocol; do not claim those outcomes from dataset counts.'],
      'training_or_evaluation_executed':False,'sampling_activated':False,'new_collection_executed':False,
      'source_files':{str(p.resolve()):sha(p) for p in [Path(__file__),baseline,current,
        B/'scope_v2_final_candidate_20261114/manifest.json',
        B/'scope_v2_fee_waiver_20261114/teacher_once/case_05/verdict.json']}}
    with (OUT/'report.json').open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'verify':new['verify_decisions'],'unresolved_verify':new['verify_by_group']['v2_unresolved'],
      'mismatched_rows':new['authorization_counts']['mismatched'],'execute_delegations':new['execution_delegations'],
      'requested_recipes':result['requested_plan_variants'],'effect_demonstrated_recipes':result['actual_effect_plan_variants']}))


if __name__=='__main__':main()
