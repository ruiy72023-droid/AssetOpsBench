"""Review-driven v3; retain immutable previous samples, no synthesized labels."""
import hashlib,json,sys,collections
from pathlib import Path
import jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'scripts/industrial'))
import migrate_workorder_intent_v1_20261110 as v1
import review_workorder_intent_v2_20261110 as v2
from industrial_agent.schemas import Action
from industrial_agent.audit import stamp
PARENT=v2.OUT;OUT=ROOT/'artifacts/industrial/workorder_intent_candidate_v3_20261110'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def migrate_reviewed(row,segment):
 rejected=[e for e in segment if e.get('kind')=='tool_rejected' and e.get('role')=='workorder']
 if rejected:action,proof=v2.recovery(row,segment)
 else:action,proof=v1.migrate_delegate(json.loads(row['messages'][1]['content']),json.loads(row['completion']),segment)
 return action,{**proof,'adjudication':'previous wording guard false-positive identified from source; typed intent, exact binding and original exclusive actual tools verified; no historical result changed'}

def main():
 policy=json.loads((OUT/'policy.json').read_text());assert policy['script_sha256']==sha(__file__) and policy['v2_data_sha256']==sha(PARENT/'sft_data/train.jsonl') and policy['v2_lineage_sha256']==sha(PARENT/'row_lineage.jsonl') and policy['source_sha256']==v1.OLD_SHA and sha(v1.SOURCE)==v1.OLD_SHA
 exclusions={x['source_sample_hash']:x for x in policy['role_conflicts']};restore={x['source_row_1based']:x for x in policy['reviewed_restorations']};assert len(exclusions)==12 and len(restore)==30
 oldlines=v1.SOURCE.read_text().splitlines(keepends=True);oldmap=[json.loads(l) for l in (PARENT/'row_lineage.jsonl').read_text().splitlines()];v2rows=[json.loads(l) for l in (PARENT/'sft_data/train.jsonl').read_text().splitlines()];assert len(oldlines)==len(oldmap)==1257
 target=OUT/'sft_data';target.mkdir(exist_ok=False);cache={};counts=collections.Counter();groups=collections.Counter();episodes=set();prev=0
 with (target/'train.jsonl').open('x',encoding='utf8') as out,(OUT/'row_lineage.jsonl').open('x',encoding='utf8') as lg:
  for i,(raw,prior) in enumerate(zip(oldlines,oldmap),1):
   original=json.loads(raw);assert prior['source_row_1based']==i and prior['source_sample_hash']==original['sample_hash'];v2sample=None
   if prior['status']!='pending_review':prev+=1;v2sample=v2rows[prev-1];assert v2sample['sample_hash']==prior['new_sample_hash']
   item={'source_row_1based':i,'source_sample_hash':original['sample_hash'],'source_row_sha256':hashlib.sha256(raw.encode()).hexdigest(),'episode_id':original['episode_id'],'group':original['group'],'source_trace':original['source_trace'],'source_state_version':original['source_state_version'],'v2_status':prior['status']}
   if original['sample_hash'] in exclusions:
    assert v2sample is not None and i not in restore;item.update(status='excluded_confirmed_role_capability_conflict',v2_candidate_row_1based=prior['candidate_row_1based'],decision=exclusions[original['sample_hash']]);counts['excluded_role_conflict']+=1
   elif i in restore:
    assert v2sample is None and prior['status']=='pending_review';segment,provenance=v1.trace_segment(original,cache);action,proof=migrate_reviewed(original,segment);state=json.loads(original['messages'][1]['content']);messages,schema=v1.new_prompt(original['messages'],state);Action.model_validate(action);jsonschema.validate(action,schema);completion=json.dumps(action,ensure_ascii=False,separators=(',',':'));sample={**original,'messages':messages,'completion':completion,'sample_hash':v1.canonical_hash(messages,completion)};assert restore[i]['source_row_sha256']==item['source_row_sha256'] and restore[i]['mode']==action['workorder_intent'];item.update(status='recovered_reviewed_wording',changes=proof,**provenance);counts['recovered']+=1
   elif v2sample is None:
    item.update(status='pending_review',triage_category=prior.get('triage_category'),triage_reason=prior.get('triage_reason'));counts['pending_original']+=1
   else:
    sample=v2sample;item.update(status='retained_from_v2',v2_candidate_row_1based=prior['candidate_row_1based'],changes=prior['changes'],source_trace_sha256=prior['source_trace_sha256'],source_input_event_index=prior['source_input_event_index'],source_segment_end_index=prior['source_segment_end_index'])
   if item['status'] in ('excluded_confirmed_role_capability_conflict','pending_review'):
    lg.write(json.dumps(item,ensure_ascii=False,separators=(',',':'))+'\n');continue
   item.update(candidate_row_1based=counts['retained']+1,new_sample_hash=sample['sample_hash']);counts['retained']+=1;counts['mode_'+item['changes']['mode']]+=1;groups[sample['group']]+=1;episodes.add(sample['episode_id']);out.write(json.dumps(sample,ensure_ascii=False,separators=(',',':'))+'\n');lg.write(json.dumps(item,ensure_ascii=False,separators=(',',':'))+'\n')
 assert prev==1152 and counts['retained']==1170 and counts['recovered']==30 and counts['pending_original']==75 and counts['excluded_role_conflict']==12
 report={'status':'candidate_pending_independent_semantic_and_coverage_decision','source_rows':1257,'parent_v2_rows':1152,'recovered_from_105':30,'still_pending_from_105':75,'excluded_role_capability_conflict':12,'candidate_rows':counts['retained'],'counts':dict(counts),'groups':dict(groups),'episodes':len(episodes),'data_sha256':sha(target/'train.jsonl'),'lineage_sha256':sha(OUT/'row_lineage.jsonl'),'source_sha256':v1.OLD_SHA,'parent_v2_sha256':sha(PARENT/'sft_data/train.jsonl'),'policy_sha256':sha(OUT/'policy.json'),'prior_failure_and_sample_gate_preserved':True,'old_data_unchanged':True,'no_paid_api':True,'accepted_for_training':False,'at':stamp()};(OUT/'migration_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
