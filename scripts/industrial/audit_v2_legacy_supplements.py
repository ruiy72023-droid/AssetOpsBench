"""Find existing paid reviews for old-group samples; no new network use."""
import base64,hashlib,importlib,json
from pathlib import Path
from industrial_agent.contract_probe import sha
from industrial_agent.judge_review_response_contract import validate_packet
from industrial_agent.judge_review_protocol import assess_necessary_conditions
R=Path(__file__).resolve().parents[2];A=R/'artifacts/industrial';B=A/'candidate_v2_reuse_acceptance_20261109';C=A/'shared_teacher_v4_filtered_candidate_v2_20261109';read=lambda p:json.loads(p.read_text());digest=lambda b:hashlib.sha256(b).hexdigest();inv=read(B/'inventory.json');rows=[json.loads(x) for x in (C/'sft_data/train.jsonl').read_bytes().splitlines()];cfg=read(Path('/opt/data/private/industrial-persistent/api_spending_control.json'));phase=read(A/'deepseek_calibration_20261108/phase_summary.json');request_map={x['row']:x['request_id'] for x in phase['successful_sample_rows']};request_map.update({66:'06cbeb09-9df4-41cb-93d5-c385543c4092',133:'e8e8'})
rid133=read(A/'reason_policy_v4_20261109/receipt_verified_summary.json')['rows'][0]['reservation_id'];files=list(A.glob('*/*/*_response.json'));by_request={};by_res={}
for p in files:
 try:
  d=read(p);by_res[d['reservation_id']]=p;by_request[d['data'].get('id')]=p
 except (KeyError,ValueError):pass
modules={'judge_stage':'judge_stages','judge_response_contract_v3':'judge_response_calibration','judge_reason_v4_sample':'judge_reason_v4_sample'}
out=[]
for z in [x for x in inv['rows'] if x['assessment']=='legacy_report_limited_evidence']:
 i=z['candidate_row'];row=rows[i];entry={'candidate_row':i,'source_row':z['source_row'],'action':z['action'],'legacy_report_status':'reviewed_no_row_flag','individual_supplement':None,'independent_local_check':None,'limitations':[]}
 try:
  f=by_res.get(rid133) if i==133 else by_request.get(request_map.get(i))
  if f:
   x=read(f);b=base64.b64decode(x['original_response_body_b64']);data=x['data'];assert digest(b)==x['raw_response_sha256'] and json.loads(b)==data;plan=read(f.parent/'plan.json');case=next(c for c in plan['cases'] if c['case_id']==x['case_id']);settled_path=Path(cfg['receipt_directory'])/(x['reservation_id']+'_settled.json');settled=read(settled_path);assert x['wire_body_sha256']==case['body_sha256']==sha(case['body']) and x['actual_request_url']==case['endpoint'] and data['model']==case['body']['model']=='deepseek-flash' and data['choices'][0]['finish_reason']=='stop' and settled['halt_reason'] is None and settled['http_status']==200 and settled['cash_usage']['usage_based_peak_upper_micro_cny'] is not None
   v=importlib.import_module('industrial_agent.'+modules[case['validation']['kind']]).validate_response(case,data['choices'][0]['message']);v=v if isinstance(v,dict) else json.loads(data['choices'][0]['message']['content']);assert v['row']==i and v['verdict']=='acceptable'
   if case['validation']['kind']=='judge_stage':
    src=case['validation']['source'];assert digest(Path(src['path']).read_bytes())==src['sha256'] and src['sample_hash']==row['sample_hash']
   else:
    packet=json.loads(case['body']['messages'][1]['content']);assert packet['candidate_action']==json.loads(row['completion']) and packet['original_actor_visible_state']==json.loads(row['messages'][-1]['content'])
   entry['individual_supplement']={'kind':case['validation']['kind'],'response_sha256':x['raw_response_sha256'],'reservation_id':x['reservation_id'],'settlement_sha256':digest(settled_path.read_bytes()),'result':'acceptable','protocol_scope':'original historical protocol, not new material-v4'}
  if i==50:
   packet=read(A/'judge_response_v3_live_20261109/next_finish_samples_offline/row_50/packet.json');validate_packet(packet);assert packet['candidate_action']==json.loads(row['completion']) and packet['original_actor_visible_state']==json.loads(row['messages'][-1]['content']);facts=assess_necessary_conditions(packet);entry['independent_local_check']={'kind':'decision_time_finish_necessary_conditions','facts':facts,'packet_sha256':packet['packet_sha256'],'semantic_verdict_not_automatically_established':True}
  if i in (22,24):
   a=json.loads(row['completion']);s=json.loads(row['messages'][-1]['content']);assert a['task_id']==s['task_id'] and a['state_version']==s['state_version'] and a['action']=='delegate_monitoring';entry['independent_local_check']={'kind':'query_read_only_delegation','task_and_state_match':True,'instruction':a['instruction'],'semantic_verdict_not_automatically_established':True}
  if not entry['individual_supplement']:entry['limitations'].append('historical group report has no independently verified raw response and settlement in selected evidence; local checks do not prove full semantic acceptability')
 except Exception as e:entry['limitations'].append('audit exception: '+type(e).__name__+': '+str(e)[:180])
 out.append(entry)
(B/'legacy_supplements.json').write_text(json.dumps({'rows':out,'network_calls':0},ensure_ascii=False,indent=2)+'\n');print(json.dumps({'total':len(out),'with_individual':sum(bool(x['individual_supplement']) for x in out),'limited_rows':[x['candidate_row'] for x in out if not x['individual_supplement']],'exceptions':[(x['candidate_row'],x['limitations']) for x in out if any('audit exception' in s for s in x['limitations'])]},ensure_ascii=False))
