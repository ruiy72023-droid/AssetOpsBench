"""Conservative, immutable lineage-preserving candidate migration; no API."""
import collections,copy,hashlib,json,sys
from pathlib import Path
import jsonschema
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.schemas import Action
from industrial_agent.methods import Methods
from industrial_agent.decision_contract import approval_options,coordinator_action_schema
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.runtime import parse_json
from industrial_agent.audit import stamp
from industrial_agent.state.store import digest
from audit_teacher_data import hidden_paths
SOURCE=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109/sft_data/train.jsonl'
OUT=ROOT/'artifacts/industrial/workorder_intent_candidate_v1_20261110'
OLD_SHA='f2204fb48499250980cea6bd3d9b0d67a4fa0791da8a5826714c7112a2e0e0da'
OLD_TEXT='Use monitoring for actual observations, knowledge for manuals/candidates, workorder for draft/proposal/approved execution. Never invent evidence or execute a write directly. Expert evidence IDs must be real.'
NEW_TEXT=OLD_TEXT+' For delegate_workorder choose workorder_intent read_or_propose, execute_workorder, or execute_control_plan. Execution requires the exact current approved proposal_id (literal control_plan for a control plan); read_or_propose cannot execute or approve.'
ALLOWED_COMMON={'sim_read_state','list_workorders','read_evidence'}
ALLOWED_READ=ALLOWED_COMMON|{'propose_workorder','propose_control_plan'}
ALLOWED_WO=ALLOWED_COMMON|{'execute_workorder'}
ALLOWED_PLAN=ALLOWED_COMMON|{'execute_control_plan'}

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canonical_hash(messages,completion):return hashlib.sha256(json.dumps([messages,completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def new_prompt(messages,state):
    out=copy.deepcopy(messages);assert len(out)==2 and out[0]['role']=='system' and out[1]['role']=='user'
    old=out[0]['content'];assert old.count(OLD_TEXT)==1;modified=old.replace(OLD_TEXT,NEW_TEXT,1)
    marker=' Schema: ';index=modified.find(marker);assert index>=0;offset=index+len(marker);_,end=json.JSONDecoder().raw_decode(modified[offset:]);
    methods=Methods(**state['method_configuration']);options=approval_options(state)
    if options!=state['approval_options']:raise ValueError('saved approval options do not match recomputation')
    schema=coordinator_action_schema(methods.action_schema(Action.model_json_schema()),options)
    out[0]['content']=modified[:offset]+json.dumps(schema)+modified[offset+end:]
    assert out[1]==messages[1]
    return out,schema

def trace_segment(row,cache):
    from industrial_agent.source_evidence import resolve_trace
    resolved=resolve_trace(row['source_trace'])
    key=str(resolved)
    if key not in cache:
        raw=resolved.read_bytes();cache[key]=(raw,[json.loads(x) for x in raw.splitlines()])
    raw,events=cache[key]
    hits=[i for i,e in enumerate(events) if e.get('kind')=='coordinator_input' and e.get('context_state_version')==row['source_state_version'] and e.get('messages')==row['messages']]
    if len(hits)!=1:raise ValueError('decision-time input mismatch or not unique')
    begin=hits[0]+1;end=next((i for i in range(begin,len(events)) if events[i].get('kind')=='coordinator_input'),len(events));seg=events[begin:end]
    acts=[e for e in seg if e.get('kind')=='coordinator_action'];a=json.loads(row['completion'])
    if len(acts)!=1 or acts[0].get('action')!=a:raise ValueError('original decision/action mismatch')
    if not any(e.get('kind')=='action_result' and e.get('action')==a['action'] for e in seg):raise ValueError('source action result missing')
    return seg,{'source_trace_sha256':hashlib.sha256(raw).hexdigest(),'source_input_event_index':hits[0],'source_segment_end_index':end}

def migrate_delegate(state,old,segment):
    a=copy.deepcopy(old)
    if a.get('operation_id') is not None:raise ValueError('delegate carries operation_id; explicit review required')
    if any(e.get('kind')=='tool_rejected' and e.get('role')=='workorder' for e in segment):raise ValueError('workorder tool rejection within original delegation')
    calls=[e for e in segment if e.get('kind')=='tool_request' and e.get('role')=='workorder'];names={e.get('name') for e in calls}
    wo='execute_workorder' in names;control='execute_control_plan' in names
    if wo and control:raise ValueError('mixed execution across workorder and control')
    if wo:
        if not names<=ALLOWED_WO:raise ValueError('workorder execution mixed with other mutating action')
        p=state.get('proposal') or {};pid=p.get('id');reqs=[e.get('arguments') or {} for e in calls if e.get('name')=='execute_workorder']
        if not pid or any(x.get('proposal_id')!=pid for x in reqs):raise ValueError('execution tool target not exact visible proposal')
        if a.get('proposal_id') not in (None,pid):raise ValueError('teacher target conflicts with visible proposal')
        a['workorder_intent']='execute_workorder';a['proposal_id']=pid
    elif control:
        if not names<=ALLOWED_PLAN:raise ValueError('control execution mixed with other mutating action')
        p=state.get('approved_plan') or {};h=p.get('hash');reqs=[e.get('arguments') or {} for e in calls if e.get('name')=='execute_control_plan']
        if not h or any(x.get('plan_hash')!=h for x in reqs):raise ValueError('execution tool hash not exact visible plan')
        if a.get('proposal_id') not in (None,'control_plan'):raise ValueError('teacher target conflicts with control_plan')
        a['workorder_intent']='execute_control_plan';a['proposal_id']='control_plan'
    else:
        if not names<=ALLOWED_READ:raise ValueError('tool not permitted in read-or-propose mode')
        if not any(e.get('kind')=='expert_result_accepted' and e.get('role')=='workorder' for e in segment):raise ValueError('no accepted workorder result to support intent')
        if a.get('proposal_id') is not None:raise ValueError('non-execution delegate carries target ID')
        a['workorder_intent']='read_or_propose'
    model=Action.model_validate(a);binding=validate_delegation(state,model)
    return a,{'mode':a['workorder_intent'],'binding':binding,'tool_names':sorted(names),'target_inserted':old.get('proposal_id')!=a.get('proposal_id'),'intent_from':'original decision-time state + actual expert tool requests; future results never inserted in input'}

def main():
    if sha(SOURCE)!=OLD_SHA:raise ValueError('accepted source data changed')
    policy=OUT/'policy.json';policy_data=json.loads(policy.read_text())
    if policy_data['script_sha256']!=sha(__file__) or policy_data['source_sha256']!=OLD_SHA:raise ValueError('immutable policy identity mismatch')
    output=OUT/'sft_data';output.mkdir(exist_ok=False);target=output/'train.jsonl';mapping=OUT/'row_lineage.jsonl';cache={};counts=collections.Counter();bygroup=collections.Counter();episodes=set();all_rows=0;missing_source=[]
    with SOURCE.open(encoding='utf8') as stream,target.open('x',encoding='utf8') as dest,mapping.open('x',encoding='utf8') as log:
     for index,line in enumerate(stream,1):
      all_rows+=1;r=json.loads(line);original=json.loads(r['completion']);entry={'source_row_1based':index,'source_row_sha256':hashlib.sha256(line.encode()).hexdigest(),'source_sample_hash':r['sample_hash'],'episode_id':r['episode_id'],'group':r['group'],'source_state_version':r['source_state_version'],'source_trace':r['source_trace']}
      try:
       if r['split']!='train' or canonical_hash(r['messages'],r['completion'])!=r['sample_hash']:raise ValueError('source split/hash mismatch')
       state=json.loads(r['messages'][1]['content']);seg,provenance=trace_segment(r,cache);entry.update(provenance)
       if state['task_id']!=original['task_id'] or state['state_version']!=original['state_version'] or state['state_version']!=r['source_state_version']:raise ValueError('original state/action identity mismatch')
       messages,schema=new_prompt(r['messages'],state);action=original;reason={'mode':'no_action_change'}
       if original['action']=='delegate_workorder':action,reason=migrate_delegate(state,original,seg)
       if hidden_paths(messages) or hidden_paths(action):raise ValueError('hidden scenario fields found')
       Action.model_validate(action);jsonschema.validate(action,schema)
       completion=json.dumps(action,ensure_ascii=False,separators=(',',':')) if action!=original else r['completion']
       sample={**r,'messages':messages,'completion':completion,'sample_hash':canonical_hash(messages,completion)}
       entry.update(status='retained',candidate_row_1based=counts['retained']+1,new_sample_hash=sample['sample_hash'],changes=reason,decision_input_preserved=True)
       dest.write(json.dumps(sample,ensure_ascii=False,separators=(',',':'))+'\n');counts['retained']+=1;counts['retained_'+reason['mode']]+=1;bygroup[r['group']]+=1;episodes.add(r['episode_id'])
      except (ValueError,KeyError,TypeError,AssertionError,PermissionError,jsonschema.ValidationError) as e:
       msg=str(e).split('\n',1)[0][:250];entry.update(status='excluded_pending_review',reason=msg,error_type=type(e).__name__);counts['excluded']+=1;counts['excluded_'+original.get('action','unknown')]+=1
      log.write(json.dumps(entry,ensure_ascii=False,separators=(',',':'))+'\n')
    assert all_rows==1257 and counts['retained']+counts['excluded']==all_rows
    summary={'status':'candidate_pending_independent_audit_semantic_review_and_acceptance','policy_sha256':sha(policy),'parent_data_sha256':OLD_SHA,'data_sha256':sha(target),'lineage_sha256':sha(mapping),'source_rows':all_rows,'counts':dict(counts),'rows_by_group':dict(bygroup),'episodes':len(episodes),'source_trace_files':len(cache),'old_dataset_unchanged':sha(SOURCE)==OLD_SHA,'no_api':True,'not_training_acceptance':True,'historic_semantic_policy_scope':'prior policy applies only exact original SHA; no automatic transfer of 27-row gate','at':stamp()};(OUT/'migration_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':main()
