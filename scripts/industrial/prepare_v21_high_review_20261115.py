"""Prepare high-reasoning alternative locally; does not authorize or send it."""
import copy,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_v21_remaining4_20261115 as a
from industrial_agent.api_sizing import input_bytes
from industrial_agent.source_bound_judge_20261114 import value_sha
source=a.OP/'post_batch_local_review';original=a.read(source/'review_plan_NOT_AUTHORIZED.json')
assert len(original['cases'])==12 and original['new_calibration_calls']==3
out=a.OP/'post_batch_local_review_high';out.mkdir(exist_ok=False)
for name in ['train_candidate_not_admitted.jsonl','row_sources.jsonl','accounting.json']:(out/name).write_bytes((source/name).read_bytes())
plan=copy.deepcopy(original)
for case in plan['cases']:
 assert case['body']['reasoning_effort']=='low'
 case['body']['reasoning_effort']='high'
 case['body_sha256']=value_sha(case['body']);case['input_bytes']=input_bytes(case['body']['messages'],case['body'])
 assert case['input_bytes']<=128000
plan.update(reasoning_effort='high',calibrations_reused=[],new_calibration_calls=3,new_calls=12,
 sum_input_bytes=sum(c['input_bytes'] for c in plan['cases']),status='alternative_pending_user_reasoning_selection_and_twelve_call_authorization')
plan['source_files'].update({str(source/'review_plan_NOT_AUTHORIZED.json'):a.sha(source/'review_plan_NOT_AUTHORIZED.json'),
 str(Path(__file__).resolve()):a.sha(__file__),str(out/'train_candidate_not_admitted.jsonl'):a.sha(out/'train_candidate_not_admitted.jsonl'),str(out/'row_sources.jsonl'):a.sha(out/'row_sources.jsonl')})
plan['protocol_difference']={'reasoning_effort':'low -> high','nine_actual_review_bodies_same_except_effort':True,
 'new_calibration_calls':3,'previous_low_calibration_not_reused':True,'output_cap':8192,
 'official_reference':'https://api-docs.deepseek.com/guides/thinking_mode/','old_low_nine_call_package_preserved':True}
a.pilot.write(out/'review_plan_NOT_AUTHORIZED.json',plan)
s=(ROOT/'scripts/industrial/run_v21_remaining4_review_20261115.py').read_text()
s=s.replace("OP=teacher.OP/'deepseek_exact_review'","OP=teacher.OP/'deepseek_high_exact_review'")
s=s.replace("SOURCE=teacher.OP/'post_batch_local_review_v2/review_plan_NOT_AUTHORIZED.json'","SOURCE=teacher.OP/'post_batch_local_review_high/review_plan_NOT_AUTHORIZED.json'")
s=s.replace("ID='v21_remaining4_deepseek_review_20261115'","ID='v21_remaining4_deepseek_high_review_20261115'")
s=s.replace('v21_remaining4_deepseek_grant_v1','v21_remaining4_deepseek_high_grant_v1')
(ROOT/'scripts/industrial/run_v21_remaining4_high_review_20261115.py').write_text(s)
print({'high_alternative_calls':12,'calibrations':3,'actual_rows':17,'new_requests':0})
