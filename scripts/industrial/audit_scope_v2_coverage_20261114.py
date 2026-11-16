"""Measure exact-file compatibility/coverage; never issue semantic acceptance."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.schemas import Action
from industrial_agent.methods import Methods
from industrial_agent.decision_contract import coordinator_action_schema,approval_options
from industrial_agent.workorder_delegation import validate_delegation
from jsonschema import validate

B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def rows(p):return list(map(json.loads,Path(p).read_text().splitlines()))
def signature(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def audit(directory):
    manifest=read(directory/'manifest.json');data=directory/'train.jsonl';canonical=directory/'canonical_all.jsonl'
    assert sha(data)==manifest['data_sha256'] and sha(canonical)==manifest['canonical_sha256']
    for path,h in manifest['frozen_inputs'].items():assert sha(path)==h,path
    selected=rows(data);all_rows=rows(canonical);index=rows(directory/'evidence_index.jsonl')
    assert len(selected)==manifest['training_rows'] and len(all_rows)==manifest['canonical_rows']==len(index)
    assert len({r['sample_hash'] for r in all_rows})==len(all_rows)
    assert {r['sample_hash'] for r in selected}<={r['sample_hash'] for r in all_rows}
    original=ROOT/'data/industrial/benchmark_v4/private.jsonl';definitions=rows(original)
    split_groups={split:{r['group'] for r in definitions if r['split']==split} for split in ['train','dev','test']}
    assert not split_groups['train']&(split_groups['dev']|split_groups['test'])
    assert {r['group'] for r in selected}==split_groups['train']
    protection=read(B/'split_scope_review_v2_20261114/policy.json');allowed=set(protection['allowed_task_ids'])
    scenes={r['task_id']:r for r in rows(B/'scenarios_combined_v2_20261114/private.jsonl')}
    authorization=defaultdict(list);recipes={};contracts={};prompts=Counter();schemas=Counter();queries=Counter();actions=Counter()
    for i,row in enumerate(all_rows,1):
        assert row['split']=='train'
        state=json.loads(row['messages'][-1]['content']);action=Action.model_validate_json(row['completion'])
        assert action.task_id==state['task_id'] and action.state_version==state['state_version']==row['source_state_version']
        validate_delegation(state,action) if action.action=='delegate_workorder' else None
        current=coordinator_action_schema(Methods(**state['method_configuration']).action_schema(Action.model_json_schema()),approval_options(state))
        validate(action.model_dump(exclude_unset=True),current)
        prompt=row['messages'][0]['content'];prefix,tail=prompt.split('Schema: ',1)
        saved,end=json.JSONDecoder().raw_decode(tail);validate(json.loads(row['completion']),saved)
        schemas['exact_current' if saved==current else 'compatible_historical_schema']+=1
        prompts[signature(prefix+'Schema: <dynamic>'+tail[end:])]+=1
        contract=state['project_simulation_contract'];h=signature(contract)
        contracts.setdefault(h,{'contract':contract,'canonical_rows':[]})['canonical_rows'].append(i)
        queries[str(state.get('verification_query_limit'))]+=1;actions[action.action]+=1
        plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
        if plan:
            status='pending' if not grant else 'revoked' if grant.get('revoked') else 'mismatched' if grant.get('plan_hash')!=plan['hash'] else 'approved'
            authorization[status].append(i)
        if action.workorder_intent=='execute_control_plan':
            assert grant.get('revoked') is False and grant['plan_hash']==plan['hash']
            h=signature(plan['steps']);p=recipes.setdefault(h,{'steps':plan['steps'],'canonical_rows':[],'episodes':set()})
            p['canonical_rows'].append(i);p['episodes'].add(row['episode_id'])
    for p in recipes.values():p['episodes']=sorted(p['episodes'])
    for status in ['pending','approved','revoked','mismatched']:assert authorization[status],status
    new_tasks={e['task_id'] for e in manifest['episodes']}|{e['task_id'] for e in read(B/'v21_revised_candidate_20261114/manifest.json')['episodes']};assert new_tasks<=allowed
    fixture_coverage=[{'task_id':task,'group':scenes[task]['group'],'family':scenes[task]['family'],
        'condition':scenes[task].get('short_condition'),
        'complete_source_reviewed_episode_present':task in new_tasks} for task in sorted(allowed)]
    report={'status':'measured_requires_overall_semantic_coverage_decision','data_sha256':sha(data),
        'canonical_sha256':sha(canonical),'canonical_rows':len(all_rows),'training_rows':len(selected),
        'authorization_state_rows':dict(authorization),'control_recipe_variants':recipes,
        'contract_variants':contracts,'prompt_versions':dict(prompts),'schema_checks':dict(schemas),
        'visible_query_limits':dict(queries),'canonical_actions':dict(actions),
        'training_actions':dict(Counter(json.loads(r['completion'])['action'] for r in selected)),
        'fixture_coverage':fixture_coverage,'eligible_conditions':len(allowed),'demonstrated_conditions':len(new_tasks),
        'missing_conditions':sorted(allowed-new_tasks),'quarantined_conditions':6,'split_policy':'20261114_scope_v2','shared_heldout_components_disclosed':True,'unseen_mechanism_generalization_claimed':False,'independent_statistical_group_count_claimed':False,
        'all60_engineering_fixtures_retained':True,'original_splits':{k:sorted(v) for k,v in split_groups.items()},
        'dev_task_count':sum(r['split']=='dev' for r in definitions),'test_task_count':sum(r['split']=='test' for r in definitions),
        'group_leakage':False,'semantic_acceptance_issued':False,'formal_sft_activated':False,
        'limits':['One synthetic asset; scenario diversity is not equipment-domain generalization.',
                  'Historical collection prompts and query32 remain disclosed; current examples retain query4.',
                  'A complete hard-pass episode also requires independent semantic and source review.',
                  'Six retained quarantined conditions remain engineering-only. Released tasks may share original heldout components; original task instances stay excluded but no unseen-component claim is valid.'],
        'frozen_files':{str(p):sha(p) for p in [data,canonical,directory/'manifest.json',original,
            ROOT/'data/industrial/benchmark_v4/public.jsonl',B/'split_scope_review_v2_20261114/policy.json',Path(__file__)]}}
    target=directory/'coverage_compatibility.json'
    with target.open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:report[k] for k in ['status','canonical_rows','training_rows','eligible_conditions','demonstrated_conditions','missing_conditions']}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('candidate',type=Path);a=p.parse_args();audit(a.candidate.resolve())
