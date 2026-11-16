"""Exact v4 campaign; independently verified calibration precedes real sample."""
import base64,hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as focus,judge_delegate_material_v4 as policy
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
R=Path(__file__).resolve().parents[2];P=R/'artifacts/industrial/candidate_v2_row873_material_v4_20261109';V3=R/'artifacts/industrial/candidate_v2_row873_format_v3_20261109';C=R/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109';read=lambda p:json.loads(p.read_text());sha_bytes=lambda b:hashlib.sha256(b).hexdigest()
def verify_old(cfg):
 from .judge_delegate_format_v3_campaign import verify_old as verify_first,validate_response as validate_v3
 first=verify_first(cfg);result=read(V3/'calibration_verified.json');plan=read(V3/'calibration/plan.json')
 if result.get('new_attempts')!=3 or result.get('all_cases_passed') is not False or not result.get('old_history_preserved') or len(result['rows'])!=3:raise SpendingBlocked('v3 failure history invalid')
 proofs=[]
 for i,(rec,case) in enumerate(zip(result['rows'],plan['cases'])):
  f=V3/'calibration'/(rec['reservation_id']+'_response.json');saved=read(f);raw=base64.b64decode(saved['original_response_body_b64']);settled=read(Path(cfg['receipt_directory'])/(rec['reservation_id']+'_settled.json'))
  if sha_bytes(raw)!=saved['raw_response_sha256'] or json.loads(raw)!=saved['data'] or saved['wire_body_sha256']!=case['body_sha256'] or saved['data']['model']!='deepseek-flash' or saved['data']['choices'][0]['finish_reason']!='stop' or settled['cash_usage']['usage_based_peak_upper_micro_cny']!=rec['cash_upper_micro_cny']:raise SpendingBlocked('v3 response or charge mismatch')
  try:validate_v3(case,saved['data']['choices'][0]['message']);error=None
  except Exception as e:error=type(e).__name__
  if (i<2 and (error is not None or settled['halt_reason'] is not None)) or (i==2 and (error!='ValueError' or settled['halt_reason']!='ValueError')):raise SpendingBlocked('v3 failure classification differs')
  proofs.append({'reservation_id':rec['reservation_id'],'raw_response_sha256':saved['raw_response_sha256'],'settlement_sha256':sha_bytes((Path(cfg['receipt_directory'])/(rec['reservation_id']+'_settled.json')).read_bytes()),'halt_reason':settled['halt_reason']})
 return {'earlier_failure':first,'v3_cases':proofs}
def build_plan(mode):
 from .contract_probe import control_snapshot,sha
 from .api_config import provenance,PROFILE_SHA256,endpoint_for_model
 from .judge_stages import contract
 from .config import load_budget
 cfg,control_sha=control_snapshot();oldproof=verify_old(cfg);proposal=read(P/'offline_plan.json');offline=proposal['cases'];cases=[]
 if mode=='calibration':
  for i,prior in zip((0,1,3,4,5),offline[:5]):
   p,body,n,material,expected,eid,hidden=policy.fixture(i)
   if sha(body)!=prior['body_sha256'] or n!=prior['input_bytes'] or expected!=prior['expected_local_only'] or n>64000:raise SpendingBlocked('calibration scope changed')
   cases.append({'case_id':prior['case_id'],'role':'judge','endpoint':endpoint_for_model('deepseek-flash'),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_material_v4_calibration','packet':p,'material':sorted(material),'expected_local_only':expected,'required_evidence_id':eid if i in (0,5) else None}})
 elif mode=='sample':
  verified=read(P/'calibration_verified.json');calplan=read(P/'calibration/plan.json')
  if not verified.get('independently_verified') or not verified.get('all_cases_passed') or not verified.get('all_financial_settlements_clean') or not verified.get('old_history_preserved') or len(verified.get('rows',[]))!=5:raise SpendingBlocked('v4 calibration not independently verified')
  for rec,case in zip(verified['rows'],calplan['cases']):
   saved=read(P/'calibration'/(rec['reservation_id']+'_response.json'));raw=base64.b64decode(saved['original_response_body_b64']);settled=read(Path(cfg['receipt_directory'])/(rec['reservation_id']+'_settled.json'));d=saved['data']
   if sha_bytes(raw)!=saved['raw_response_sha256'] or json.loads(raw)!=d or saved['wire_body_sha256']!=case['body_sha256'] or saved['actual_request_url']!=case['endpoint'] or d['model']!='deepseek-flash' or d['choices'][0]['finish_reason']!='stop' or settled['halt_reason'] is not None or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None:raise SpendingBlocked('v4 calibration response or settlement invalid')
   validate_response(case,d['choices'][0]['message'])
  p=read(C/'replacement_sample_pending/packet.json');s=p['original_actor_visible_state'];material=focus.material_evidence(p);hidden=[eid for eid,e in s['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in material];body,n=policy.render(p,hidden);prior=offline[5]
  if sha(body)!=prior['body_sha256'] or n!=prior['input_bytes'] or not 64000<n<=80000 or p['row']!=873:raise SpendingBlocked('candidate scope changed')
  cases=[{'case_id':prior['case_id'],'role':'judge','endpoint':endpoint_for_model('deepseek-flash'),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_material_v4_sample','packet':p,'material':sorted(material)}}]
 else:raise SpendingBlocked('unknown campaign phase')
 return {'schema':'industrial_judge_delegate_material_v4_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'old_failure_proof':oldproof,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one fixed phase; no dataset or training acceptance'}
def validate_response(case,message):
 v=policy.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
 if case['validation']['kind']=='judge_delegate_material_v4_calibration':
  if v['verdict']!=case['validation']['expected_local_only']:raise ValueError('calibration verdict mismatch')
  eid=case['validation']['required_evidence_id']
  if eid and eid not in v['evidence_refs']:raise ValueError('required evidence citation missing')
 elif v['verdict']!='acceptable':raise SemanticSourceReviewRequired('candidate requires source adjudication')
 return v
