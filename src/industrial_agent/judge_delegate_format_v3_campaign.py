"""Exact, bounded v3 calibration or post-verified candidate review."""
import base64,hashlib,json
from pathlib import Path
from . import judge_delegate_focused_v1 as focus,judge_delegate_format_v3 as fmt
from .judge_candidate_v4_sampling import SemanticSourceReviewRequired
from .spending import SpendingBlocked
R=Path(__file__).resolve().parents[2];P=R/'artifacts/industrial/candidate_v2_row873_format_v3_20261109';OLD=R/'artifacts/industrial/candidate_v2_row873_review_20261109';C=R/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v2_20261109'
read=lambda p:json.loads(p.read_text())
def verify_old(cfg):
 f=next((OLD/'campaign').glob('*_response.json'));r=read(f);raw=base64.b64decode(r['original_response_body_b64']);s=read(Path(cfg['receipt_directory'])/(r['reservation_id']+'_settled.json'));v=read(OLD/'samples_verified.json');c=read(OLD/'campaign/plan.json')['cases'][0]
 if (hashlib.sha256(raw).hexdigest()!=r['raw_response_sha256'] or json.loads(raw)!=r['data'] or r['wire_body_sha256']!=c['body_sha256'] or r['data']['choices'][0]['finish_reason']!='stop' or json.loads(r['data']['choices'][0]['message']['content']).get('type')!='json_object' or s['halt_reason']!='ValidationError' or s['cash_usage']['usage_based_peak_upper_micro_cny']!=94822 or v['paid_attempts']!=1 or v['rows'][0]['case_passed']):raise SpendingBlocked('old failure reconciliation mismatch')
 return {'response_sha256':r['raw_response_sha256'],'settled_sha256':hashlib.sha256((Path(cfg['receipt_directory'])/(r['reservation_id']+'_settled.json')).read_bytes()).hexdigest(),'reservation_id':r['reservation_id'],'failure':'ValidationError','cash_upper_micro_cny':94822}
def build_plan(mode):
 from .contract_probe import control_snapshot,sha
 from .api_config import provenance,PROFILE_SHA256,endpoint_for_model
 from .judge_stages import contract
 from .config import load_budget
 cfg,control_sha=control_snapshot();proof=verify_old(cfg);proposal=read(P/'offline_plan.json');offline=proposal['cases'];cases=[]
 if mode=='calibration':
  for i,prior in zip((0,1,3),offline[:3]):
   p,_,_,material,expected,eid=focus.synthetic_fixture(i);body,n=fmt.render(p,[eid] if i==3 else []);kind='judge_delegate_format_v3_calibration'
   if sha(body)!=prior['body_sha256'] or n!=prior['input_bytes'] or prior['expected_local_only']!=expected:raise SpendingBlocked('synthetic plan drift')
   cases.append({'case_id':prior['case_id'],'role':'judge','endpoint':endpoint_for_model('deepseek-flash'),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':kind,'packet':p,'material':sorted(material),'expected_local_only':expected,'required_evidence_id':eid if i==0 else None}})
 elif mode=='sample':
  verify=read(P/'calibration_verified.json');calplan=read(P/'calibration/plan.json')
  if not verify.get('independently_verified') or not verify.get('all_cases_passed') or not verify.get('all_financial_settlements_clean') or verify.get('old_history_preserved') is not True or len(verify.get('rows',[]))!=3:raise SpendingBlocked('calibration not independently verified')
  for prev,priorcase in zip(verify['rows'],calplan['cases']):
   f=P/'calibration'/(prev['reservation_id']+'_response.json');r=read(f);raw=base64.b64decode(r['original_response_body_b64']);settled=read(Path(cfg['receipt_directory'])/(prev['reservation_id']+'_settled.json'))
   if hashlib.sha256(raw).hexdigest()!=r['raw_response_sha256'] or json.loads(raw)!=r['data'] or r['wire_body_sha256']!=priorcase['body_sha256'] or r['actual_request_url']!=priorcase['endpoint'] or r['data']['model']!='deepseek-flash' or r['data']['choices'][0]['finish_reason']!='stop' or settled['halt_reason'] is not None or (settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny') is None:raise SpendingBlocked('invalid calibration response or settlement')
   validate_response(priorcase,r['data']['choices'][0]['message'])
  p=read(C/'replacement_sample_pending/packet.json');s=p['original_actor_visible_state'];material=focus.material_evidence(p);hidden=[eid for eid,e in s['evidence'].items() if e.get('source_tool') in focus.DOCS and eid not in material];body,n=fmt.render(p,hidden);prior=offline[3]
  if sha(body)!=prior['body_sha256'] or n!=prior['input_bytes'] or n>80000 or p['row']!=873:raise SpendingBlocked('sample plan drift')
  cases=[{'case_id':prior['case_id'],'role':'judge','endpoint':endpoint_for_model('deepseek-flash'),'body':body,'body_sha256':sha(body),'input_reserved_bytes':n,'reservation_units':n+8192,'validation':{'kind':'judge_delegate_format_v3_sample','packet':p,'material':sorted(material)}}]
 else:raise SpendingBlocked('invalid mode')
 return {'schema':'industrial_judge_delegate_format_v3_'+mode,'api_profile_sha256':PROFILE_SHA256,'api':provenance(),'stage_contract':contract(),'budget_sha256':load_budget()[1]['sha256'],'spending_control_sha256':control_sha,'old_failure_proof':proof,'endpoint':cases[0]['endpoint'],'cases':cases,'max_calls':len(cases),'reservation_limit':sum(c['reservation_units'] for c in cases),'cash_reservation_upper_micro_cny':sum(c['input_reserved_bytes']*2+8192*8 for c in cases),'max_output_tokens_each':8192,'stop_on_first_error':True,'automatic_retries':0,'ordinary_paid_stays_paused':True,'estimated_cny_if_contract_honored':None,'acceptance_scope':'one fixed phase; no dataset or training acceptance'}
def validate_response(case,message):
 v=fmt.validate(case['validation']['packet'],case['body'],message,case['validation']['material'])
 if case['validation']['kind']=='judge_delegate_format_v3_calibration':
  if v['verdict']!=case['validation']['expected_local_only']:raise ValueError('synthetic verdict mismatch')
  eid=case['validation']['required_evidence_id']
  if eid and eid not in v['evidence_refs']:raise ValueError('required original citation absent')
 elif v['verdict']!='acceptable':raise SemanticSourceReviewRequired('candidate requires source adjudication')
 return v
