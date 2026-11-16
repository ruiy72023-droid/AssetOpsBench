"""Recover authentic exact-body historical calibrations; no model requests."""
import copy,json,sqlite3,sys,base64,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import validate
import run_v21_remaining4_20261115 as a

source=a.OP/'post_batch_local_review';original=a.read(source/'review_plan_NOT_AUTHORIZED.json')
assert original['new_calibration_calls']==3 and original['cases'][:3][0]['rows']==[-1]
candidates=['scope_v2_reuse_review_current_guard_20261114','scope_v2_reuse_independent_review_20261114','semantic_pilot_v6_v2_20261114','semantic_pilot_v6_v1_20261114','reset_review_v6_20261114','v19_failure_independent_review_20261114']
cfg=a.read(a.OP/'case_01/pilot_control.json');accepted=None;attempts=[]
with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
 for candidate in candidates:
  directory=a.B/candidate;proof=[]
  try:
   old=a.read(directory/'plan.json')
   for newcase,oldcase in zip(original['cases'][:3],old['cases'][:3]):
    assert newcase['body']==oldcase['body'] and newcase['rows']==oldcase['rows'] and value_sha(newcase['body'])==oldcase['body_sha256']
    result_path=directory/(oldcase['case_id']+'.json');result=a.read(result_path)
    assert result['transport_and_format_passed'] and result['calibration_passed']
    response_path=directory/(result['reservation_id']+'_response.json');response=a.read(response_path)
    assert response['body_sha256']==newcase['body_sha256'] and response['http_status']==200 and response['data']['model']=='deepseek-flash'
    assert response['data']['choices'][0]['finish_reason']=='stop'
    if 'raw_response_b64' in response:
     raw=base64.b64decode(response['raw_response_b64']);assert hashlib.sha256(raw).hexdigest()==response['raw_response_sha256'] and json.loads(raw)==response['data']
    judgment=validate(response['data']['choices'][0]['message'],newcase['rows'])
    assert judgment['rows'][0]['verdict']==newcase['expected_calibration']
    ledger=db.execute('select actual,status from reservations where id=?',(result['reservation_id'],)).fetchone()
    assert ledger and ledger[0]==result['usage']['total_tokens']==response['data']['usage']['total_tokens'] and ledger[1]=='http_200'
    proof.append({'rows':newcase['rows'],'body_sha256':newcase['body_sha256'],'expected':newcase['expected_calibration'],'reservation_id':result['reservation_id'],'sources':{str(p):a.sha(p) for p in [directory/'plan.json',result_path,response_path]}})
   assert len(proof)==3
   accepted=proof;attempts.append({'source':candidate,'status':'exact_body_receipt_and_settlement_verified'});break
  except (AssertionError,KeyError,FileNotFoundError,ValueError) as error:
   attempts.append({'source':candidate,'status':'not_reused','reason':type(error).__name__})
assert accepted,'Preserve original twelve-call plan if authentic reuse cannot be proved.'
out=a.OP/'post_batch_local_review_v2';out.mkdir(exist_ok=False)
for name in ['train_candidate_not_admitted.jsonl','row_sources.jsonl','accounting.json']:(out/name).write_bytes((source/name).read_bytes())
a.pilot.write(out/'calibration_reuse.json',{'status':'three_exact_historical_calibrations_reused_no_requests','attempts':attempts,'receipts':accepted,'original_successful_review_plan_had_no_calibration_cases':True,'sources':{str(Path(__file__).resolve()):a.sha(__file__)}})
plan=copy.deepcopy(original);plan.update(cases=original['cases'][3:],new_calls=len(original['cases'])-3,calibrations_reused=accepted,new_calibration_calls=0,sum_input_bytes=sum(c['input_bytes'] for c in original['cases'][3:]))
plan['source_files'].update({str(source/'review_plan_NOT_AUTHORIZED.json'):a.sha(source/'review_plan_NOT_AUTHORIZED.json'),str(out/'calibration_reuse.json'):a.sha(out/'calibration_reuse.json'),str(out/'train_candidate_not_admitted.jsonl'):a.sha(out/'train_candidate_not_admitted.jsonl'),str(out/'row_sources.jsonl'):a.sha(out/'row_sources.jsonl')})
a.pilot.write(out/'review_plan_NOT_AUTHORIZED.json',plan)
print(json.dumps({'rows':plan['rows'],'new_calls':plan['new_calls'],'calibrations_reused':len(accepted),'new_requests':0}))
