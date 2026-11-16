"""Read-only prior-trace cross-check; do not put future trace in Judge input."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
source=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105';raw=(source/'sft_data/train.jsonl').read_bytes();manifest=json.loads((source/'sampling_manifest_candidate.json').read_text())
if hashlib.sha256(raw).hexdigest()!=manifest['candidate_data_sha256']:raise ValueError('candidate SHA mismatch')
rows=[json.loads(x) for x in raw.splitlines()];audited=[]
for sample in manifest['samples']:
 i=sample['candidate_row_0based'];row=rows[i];a=json.loads(row['completion'])
 if a['action']!='verify_operation':continue
 if row['sample_hash']!=sample['sample_hash']:raise ValueError('sample mapping mismatch')
 state=json.loads(row['messages'][-1]['content']);path=Path(row['source_trace']);raw_trace=path.read_bytes();events=[json.loads(x) for x in raw_trace.splitlines()]
 positions=[j for j,e in enumerate(events) if e.get('kind')=='coordinator_action' and e.get('context_state_version')==row['source_state_version'] and e.get('action',{}).get('action')=='verify_operation' and e.get('action',{}).get('operation_id')==a['operation_id']]
 if len(positions)!=1:raise ValueError('unique decision trace event required')
 prior=sum(e.get('kind')=='coordinator_action' and e.get('action',{}).get('action')=='verify_operation' and e.get('action',{}).get('operation_id')==a['operation_id'] for e in events[:positions[0]])
 visible=state['verification_query_counts'].get(a['operation_id'],0)
 if prior!=visible:raise ValueError('visible counter differs from prior trace')
 audited.append({'row':i,'sample_hash':row['sample_hash'],'source_state_version':row['source_state_version'],'trace_sha256':hashlib.sha256(raw_trace).hexdigest(),
                 'unique_decision_event':True,'prior_trace_count':prior,'visible_count':visible,'matches':True})
if len(audited)!=5:raise ValueError('expected five operation-verification samples')
out={'candidate_sha256':manifest['candidate_data_sha256'],'verification_samples':audited,'all_match':True,'future_events_transmitted_to_judge':False,'paid_calls':0,'semantic_acceptance':False}
path=ROOT/'artifacts/industrial/nonfinish_protocol_20261109/verification_counter_trace_audit.json';path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'verification_samples':len(audited),'all_match':True,'paid_calls':0}))
