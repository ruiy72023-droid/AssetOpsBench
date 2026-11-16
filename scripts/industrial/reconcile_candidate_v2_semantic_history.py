"""Map heterogeneous reviews to candidate v2 without rewriting their protocols."""
import base64,hashlib,json
from pathlib import Path
R=Path(__file__).resolve().parents[2]; A=R/'artifacts/industrial'; C=A/'shared_teacher_v4_filtered_candidate_v2_20261109'; O=A/'candidate_v2_row873_review_20261109'
def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
m=read(C/'sampling_manifest_candidate_v2.json'); reports=read(A/'v4_audit_20261105/semantic_adjudication_v1_20261105/reviewed_source_reports.json'); legacy=[]
for x in reports:
 p=R/x['path'];assert sha(p)==x['sha256']; d=read(p);legacy.append((p,d))
new={}
for folder in ['candidate_action_audit_20261109','candidate_remaining3_20261109','row1072_16k_20261109']:
 p=A/folder/'receipt_verified_summary.json';d=read(p)
 for x in d['rows']:
  if x.get('case_passed') and x.get('settlement_halt_reason') is None and x.get('judgment',{}).get('verdict')=='acceptable':new[x['row']]={'summary':str(p.relative_to(R)),'summary_sha256':sha(p),'request_id':x['request_id'],'reservation_id':x['reservation_id'],'protocol':x['judgment']['protocol_id'],'status':'original_protocol_pass_with_clean_settlement'}
for folder in ['focused_v2_row1200_20261109','delegate_v2_missing_20261109','delegate_80k_20261109']:
 p=A/folder/'samples_verified.json';d=read(p)
 for x in d['rows']:
  if x.get('case_passed') and x.get('settlement_halt_reason') is None and x.get('judgment',{}).get('verdict')=='acceptable':new[x['judgment']['row']]={'summary':str(p.relative_to(R)),'summary_sha256':sha(p),'request_id':x['request_id'],'reservation_id':x['reservation_id'],'protocol':x['judgment']['protocol_id'],'status':'original_protocol_pass_with_clean_settlement'}
phase=A/'deepseek_calibration_20261108/phase_summary.json';ph=read(phase); x=next(x for x in ph['successful_sample_rows'] if x['row']==1225)
from industrial_agent.judge_stages import validate_response
old_dir=A/'deepseek_calibration_20261108/review_3'; old_response=read(old_dir/'caef2edf68ae405d997420034ac532df_response.json');old_case=read(old_dir/'plan.json')['cases'][0];old_raw=base64.b64decode(old_response['original_response_body_b64']);cfg=read(Path('/opt/data/private/industrial-persistent/api_spending_control.json'));receipt=read(Path(cfg['receipt_directory'])/(old_response['reservation_id']+'_settled.json'))
assert hashlib.sha256(old_raw).hexdigest()==old_response['raw_response_sha256'] and json.loads(old_raw)==old_response['data'] and old_response['data']['id']==x['request_id'] and old_response['data']['model']=='deepseek-flash' and old_response['data']['choices'][0]['finish_reason']=='stop' and receipt['halt_reason'] is None and receipt['http_status']==200 and receipt['cash_usage']['usage_based_peak_upper_micro_cny'] is not None
validate_response(old_case,old_response['data']['choices'][0]['message'])
new[1225]={'summary':str(phase.relative_to(R)),'summary_sha256':sha(phase),'request_id':x['request_id'],'raw_response_sha256':old_response['raw_response_sha256'],'reservation_id':old_response['reservation_id'],'protocol':'historical_deepseek_review_not_v4','status':'historical_protocol_pass_with_clean_settlement'}
rows=[]
for sample in m['samples']:
 src=sample['source_row_0based'];parent=sample['parent_candidate_row_0based']; item={'group':sample['group'],'candidate_row':sample['candidate_row_0based'],'parent_row':parent,'source_row':src,'sample_hash':sample['sample_hash']};hits=[]
 for p,d in legacy:
  if src in d['rows']:
   issues=[x for x in d['judgment'].get('issues',[]) if x.get('row')==src];hits.append({'path':str(p.relative_to(R)),'sha256':sha(p),'status':d['status'],'row_specific_issues':issues,'protocol':'legacy_group_review_not_v4'})
 if hits:item['legacy_evidence']=hits
 if parent in new:item['newer_evidence']=new[parent]
 if parent==874:item['current_review']={'summary':str((O/'samples_verified.json').relative_to(R)),'summary_sha256':sha(O/'samples_verified.json'),'status':'INVALID_schema_additional_type_and_settlement_halt','reusable_as_pass':False}
 if parent==874:item['assessment']='pending_due_invalid_response_and_halt'
 elif parent==1225:item['assessment']='historical_deepseek_pass_original_scope_not_v4'
 elif parent in new:item['assessment']='original_protocol_pass_reuse_candidate_subject_to_source_reconciliation'
 elif hits and all(h['status']=='reviewed' and not h['row_specific_issues'] for h in hits):item['assessment']='legacy_evidence_reuse_candidate_only_not_v4'
 else:item['assessment']='additional_reconciliation_needed'
 rows.append(item)
out={'candidate_sha256':m['candidate_data_sha256'],'policy_status':'proposed_not_frozen','policy':['Bind sample to original source row, content hash and actor-visible time; inspect conflict and original citations.','Preserve protocol version, model, scope and raw response; do not describe legacy evidence as v4.','A protocol pass needs complete validated output, original applicable rules and clean recorded usage/settlement; failed or truncated responses cannot become passes by silently editing them.','Legacy reviewed batches may inform original-scope evidence only when integrity is verified, no row-specific issue exists, and source conflicts are independently resolved; they do not supply missing v4 calibration or guarantee whole dataset quality.','Conflicting or incomplete evidence requires isolation or adjudication; one sample review does not prove all rows in its group.'], 'rows':rows,'counts':{k:sum(r['assessment']==k for r in rows) for k in sorted({r['assessment'] for r in rows})},'accepted_for_training':False,'automatic_api_retry':False}
(O/'historical_review_reconciliation.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps(out['counts'],ensure_ascii=False))
