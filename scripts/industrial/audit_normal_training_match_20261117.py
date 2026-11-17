"""Read-only audit of frozen coordinator labels and normal-workflow coverage."""
import collections,hashlib,json,sys
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src')]
from industrial_agent.normal_prompt_20261117 import compact_messages
DATA=ROOT/'artifacts/industrial/execution_20261116/final_candidate/conservative_train_view.jsonl'
OUT=ROOT/'artifacts/industrial/normal_primary_20261117/training_match_audit.json'
def main():
    raw=DATA.read_bytes();before=hashlib.sha256(raw).hexdigest();rows=[json.loads(s) for s in raw.decode().splitlines()];episodes={};actions=collections.Counter();ready=collections.Counter();schema_errors=[];control_recipes=[];transition=collections.Counter();normal_rows=[]
    for i,r in enumerate(rows):
        a=json.loads(r['completion']);view=json.loads(r['messages'][-1]['content']);schema=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1])[0];actions[a['action']]+=1
        episodes.setdefault(r['episode_id'],{'group':r['group'],'row0':[],'goal':view['goal']})['row0'].append(i)
        # Schema validity applies to original typed JSON; preserve all labels and nulls.
        errors=list(Draft202012Validator(schema).iter_errors(a))
        if errors:schema_errors.append({'row0':i,'errors':[str(e.message)[:180] for e in errors[:3]]})
        reordered=json.loads(compact_messages(view,schema)[-1]['content']);assert reordered==view
        if any(o.get('status')=='ready_for_approval' and o.get('kind')=='workorder' for o in view.get('approval_options',[])):ready[a['action']]+=1
        if a['action']=='delegate_workorder':transition[a.get('workorder_intent','missing')]+=1
    families=collections.Counter(v['group'] for v in episodes.values());restores=[(eid,e) for eid,e in episodes.items() if e['group']=='v2_restore']
    for eid,e in restores:
        recipe='"action"' in e['goal'] and 'sim_' in e['goal']
        explicit_chain=any(t in e['goal'] for t in ['停机检查清洗启动','停机、检查、清洗、启动','控制方案按此顺序'])
        normal_rows.append({'episode_id':eid,'rows':len(e['row0']),'first_row0':e['row0'][0],'public_goal_contains_machine_readable_recipe':recipe,'public_goal_contains_explicit_control_chain':explicit_chain,'goal':e['goal']})
    assert hashlib.sha256(DATA.read_bytes()).hexdigest()==before
    report={'status':'read_only_match_audit_completed','data':str(DATA),'sha256':before,'rows':len(rows),'episodes':len(episodes),'coordinator_only_labels':True,'expert_model_weights_trained_by_this_file':False,'episode_counts':dict(families),'action_counts':dict(actions),'ready_workorder_labels':dict(ready),'workorder_intent_counts':dict(transition),'original_schema_errors':schema_errors,'lossless_candidate_view_reordering_all_rows':True,'restore_episodes':normal_rows,'restore_episode_count':len(restores),'restore_with_machine_readable_recipes':sum(e['public_goal_contains_machine_readable_recipe'] for e in normal_rows),'restore_with_explicit_control_chain':sum(e['public_goal_contains_explicit_control_chain'] for e in normal_rows),'coverage_interpretation':{'already_demonstrated':['observations and retrieval delegation','requesting exact approval','executing approved workorder/control plans','feedback verification and workorder closure'],'not_proven_sufficient':['Autonomous remedy selection from an open-ended problem rather than a supplied procedure.','Broad physical-fault or cross-equipment generalization.'],'missing_approval_label_is_not_root_cause':ready.get('request_approval',0)>0,'new_collection_required_before_step7':True,'decision':'Keep frozen1198; all15 restore goals supply a procedure, so attempt the approved fixed3 open-ended train episodes once and admit only whole independently accepted episodes to a new version. Remaining gaps stay disclosed; no evaluated dev trajectory enters training.'},'legacy_limits_preserved':'Existing semantic objections, recipe-bearing goals, family imbalance and same-mechanism overlap remain disclosed.','prompt_compatibility':'Candidate preserves every view key/value and action schema; original system prompts/labels remain byte-identical. Changed inference wording creates a disclosed presentation mismatch, not a rewritten training set.','training_file_modified':False,'new_training_rows':0,'sft_started':False}
    with OUT.open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:report[k] for k in ['rows','episodes','restore_episode_count','restore_with_machine_readable_recipes','restore_with_explicit_control_chain','ready_workorder_labels']},ensure_ascii=False));print('schema_error_rows',len(schema_errors))
if __name__=='__main__':main()
