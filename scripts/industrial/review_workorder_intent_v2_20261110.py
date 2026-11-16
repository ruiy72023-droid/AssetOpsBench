"""Version 2: recover only trace-proven intent despite bounded expert failures."""
import copy,hashlib,json,sys,collections
from pathlib import Path
import jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'scripts/industrial'))
import migrate_workorder_intent_v1_20261110 as v1
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.audit import stamp
PARENT=v1.OUT;OUT=ROOT/'artifacts/industrial/workorder_intent_candidate_v2_20261110'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def recovery(row,seg):
    rejected=[e for e in seg if e.get('kind')=='tool_rejected' and e.get('role')=='workorder']
    if not rejected:raise ValueError('no historic workorder tool rejection to adjudicate')
    # Only the classification attempt excludes rejection events; the immutable
    # original trace and all rejected results are recorded in full as evidence.
    filtered=[e for e in seg if not (e.get('kind')=='tool_rejected' and e.get('role')=='workorder')]
    state=json.loads(row['messages'][1]['content']);old=json.loads(row['completion']);action,proof=v1.migrate_delegate(state,old,filtered);mode=proof['mode']
    allowed={'read_or_propose':v1.ALLOWED_READ|{'submit_expert_result'},'execute_workorder':v1.ALLOWED_WO|{'submit_expert_result'},'execute_control_plan':v1.ALLOWED_PLAN|{'submit_expert_result'}}[mode]
    for event in rejected:
        name=event.get('name');result=event.get('result') or {};kind=result.get('error_kind')
        if name not in allowed or str(name).startswith('execute_') or kind not in {'ValidationError','ValueError','KeyError'}:raise ValueError('rejected tool not safely within classified intent')
    if not any(e.get('kind')=='expert_result_accepted' and e.get('role')=='workorder' for e in seg):raise ValueError('no eventual accepted expert result')
    proof.update(historical_tool_rejections=[{'tool':e.get('name'),'error_kind':(e.get('result') or {}).get('error_kind'),'error':(e.get('result') or {}).get('error')} for e in rejected],historical_failure_preserved=True,recovery_basis='same source action and visible approved state, actual allowed tool requests, eventual expert result; rejected events remain historical failures')
    return action,proof

def classify_failure(entry,error):
    reason=entry.get('reason','');text=str(error).split('\n',1)[0][:250]
    if 'mixed' in text or 'mixed' in reason:return 'contract_conflict_mixed_tools',text
    if 'target' in text or 'proposal ID' in text or 'approval absent' in text:return 'binding_or_source_conflict',text
    if 'rejection' in reason:return 'expert_rejection_needs_individual_review',text
    if 'operation_id' in reason:return 'unused_or_ambiguous_operation_id',text
    if 'cannot grant' in reason or 'cannot instruct' in reason:return 'instruction_semantics_or_conservative_text_guard',text
    return 'insufficient_evidence_or_other',text

def main():
    policy=json.loads((OUT/'policy.json').read_text());assert policy['script_sha256']==sha(__file__) and policy['v1_data_sha256']==sha(PARENT/'sft_data/train.jsonl') and policy['source_sha256']==v1.OLD_SHA and sha(v1.SOURCE)==v1.OLD_SHA
    oldlines=v1.SOURCE.read_text().splitlines(keepends=True);v1map=[json.loads(l) for l in (PARENT/'row_lineage.jsonl').read_text().splitlines()];v1rows=[json.loads(l) for l in (PARENT/'sft_data/train.jsonl').read_text().splitlines()];assert len(oldlines)==len(v1map)==1257
    destdir=OUT/'sft_data';destdir.mkdir(exist_ok=False);cache={};counts=collections.Counter();reasons=collections.Counter();groups=collections.Counter();episodes=set();prev=0
    with (destdir/'train.jsonl').open('x',encoding='utf8') as out,(OUT/'row_lineage.jsonl').open('x',encoding='utf8') as lineage,(OUT/'triage_158.jsonl').open('x',encoding='utf8') as triage:
     for i,(raw,prior) in enumerate(zip(oldlines,v1map),1):
      row=json.loads(raw);assert prior['source_row_1based']==i and prior['source_sample_hash']==row['sample_hash'];record={'source_row_1based':i,'source_row_sha256':hashlib.sha256(raw.encode()).hexdigest(),'source_sample_hash':row['sample_hash'],'episode_id':row['episode_id'],'group':row['group'],'source_state_version':row['source_state_version'],'source_trace':row['source_trace'],'v1_status':prior['status'],'v1_reason':prior.get('reason')}
      if prior['status']=='retained':
       prev+=1;sample=v1rows[prev-1];assert sample['sample_hash']==prior['new_sample_hash'];record.update(status='retained_from_v1',changes=prior['changes'],source_trace_sha256=prior['source_trace_sha256'],source_input_event_index=prior['source_input_event_index'],source_segment_end_index=prior['source_segment_end_index'])
      else:
       try:
        seg,provenance=v1.trace_segment(row,cache);action,proof=recovery(row,seg);state=json.loads(row['messages'][1]['content']);messages,schema=v1.new_prompt(row['messages'],state);Action.model_validate(action);jsonschema.validate(action,schema);completion=json.dumps(action,ensure_ascii=False,separators=(',',':'));sample={**row,'messages':messages,'completion':completion,'sample_hash':v1.canonical_hash(messages,completion)};record.update(status='recovered_expert_failure',changes=proof,**provenance);counts['recovered']+=1;counts['recovered_'+proof['mode']]+=1
       except (ValueError,KeyError,TypeError,AssertionError,PermissionError,jsonschema.ValidationError) as e:
        category,reason=classify_failure(prior,e);record.update(status='pending_review',triage_category=category,triage_reason=reason);counts['pending']+=1;reasons[category]+=1;triage.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n');lineage.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n');continue
       triage.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
      record.update(candidate_row_1based=counts['retained']+1,new_sample_hash=sample['sample_hash']);counts['retained']+=1;counts['mode_'+record['changes']['mode']]+=1;groups[row['group']]+=1;episodes.add(row['episode_id']);out.write(json.dumps(sample,ensure_ascii=False,separators=(',',':'))+'\n');lineage.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
    assert prev==1099 and counts['retained']+counts['pending']==1257 and counts['recovered']+counts['pending']==158
    result={'status':'candidate_pending_semantic_and_coverage_review','source_rows':1257,'v1_rows':1099,'recovered':counts['recovered'],'pending':counts['pending'],'candidate_rows':counts['retained'],'counts':dict(counts),'pending_categories':dict(reasons),'groups':dict(groups),'episodes':len(episodes),'data_sha256':sha(destdir/'train.jsonl'),'lineage_sha256':sha(OUT/'row_lineage.jsonl'),'triage_sha256':sha(OUT/'triage_158.jsonl'),'parent_v1_sha256':sha(PARENT/'sft_data/train.jsonl'),'source_sha256':v1.OLD_SHA,'policy_sha256':sha(OUT/'policy.json'),'old_data_unchanged':True,'original_failures_preserved':True,'no_paid_api':True,'accepted_for_training':False,'at':stamp()};(OUT/'migration_summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
