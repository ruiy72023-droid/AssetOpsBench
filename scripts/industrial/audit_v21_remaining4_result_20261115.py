"""Read-only production audit plus append-only result evidence; no model calls."""
import json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_v21_remaining4_20261115 as a
from industrial_agent.source_bound_judge_20261114 import value_sha
out=a.OP;manifest=a.read(out/'manifest.json');report=a.read(out/'report.json')
assert (out/'OPERATION_CLOSED.json').exists() and len(report['results'])==4
for p,h in manifest['files'].items():assert a.sha(p)==h,p
cfg=a.read(out/'case_01/pilot_control.json');actual=[];checkpoints=[]
with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
 db.row_factory=sqlite3.Row
 rows=[dict(r) for r in db.execute('SELECT o.reservation_id,o.model,o.usage_json,r.actual,r.status FROM operation_accounting o JOIN reservations r ON r.id=o.reservation_id WHERE o.operation_id=?',(a.OP_ID,))]
 assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0]==0
 byid={r['reservation_id']:r for r in rows}
 for entry in manifest['cases']:
  case=Path(entry['directory']);v=a.read(case/'verdict.json');cm=a.read(case/'checkpoint/manifest.json')
  assert v['classification']=='hard_pass_pending_review' and not v['stop_reasons']
  assert v['score']['success'] and v['score']['checks']['no_writes'] and v['score']['checks']['post_boundary_actions']
  for name,h in cm['files'].items():assert a.sha(case/'checkpoint'/name)==h,name
  checkpoints.append({'task_id':entry['task_id'],'checkpoint_manifest_sha256':a.sha(case/'checkpoint/manifest.json'),'files_verified':len(cm['files'])})
  for response_file in case.glob('*_response.json'):
   rid=response_file.name.removesuffix('_response.json');r=byid[rid];response=a.read(response_file)['data'];usage=response['usage']
   assert response['model']==r['model'] and usage['total_tokens']==r['actual']==json.loads(r['usage_json'])['total_tokens'] and r['status']=='http_200'
   actual.append({'reservation_id':rid,'model':r['model'],'actual_tokens':r['actual'],'response':str(response_file),'response_sha256':a.sha(response_file)})
 assert len(actual)==len(rows)==36 and len({r['reservation_id'] for r in actual})==36
raw=a.B/'scope_v2_final_candidate_20261114/train.jsonl';view=a.B/'v21_local_acceptance_20261115/conservative_train_view.jsonl'
assert a.sha(raw)=='8dc06b74cb89f7082c5a6ebe561e285f0d686b227c5759880cf6bd89f88fbe05'
assert a.sha(view)=='b5e8d8722988cf45c954e13e378a7b90ff95c41dd371bce7e8b757aa52f81ce9'
review=out/'deepseek_exact_review';plan=a.read(review/'plan.json');source=a.read(out/'post_batch_local_review_v2/review_plan_NOT_AUTHORIZED.json')
assert plan['rows']==17 and len(plan['cases'])==9 and len(plan['calibrations_reused'])==3
covered=[i for c in plan['cases'] for i in c['rows']];assert sorted(covered)==list(range(17)) and len(covered)==len(set(covered))
for case in plan['cases']:assert value_sha(case['body'])==case['body_sha256'] and case['body']['model']=='deepseek-flash' and case['input_bytes']<=128000
for calibration in plan['calibrations_reused']:
 for p,h in calibration['sources'].items():assert a.sha(p)==h
assert not (review/'execution_started.json').exists() and not (review/'approved_grant.json').exists()
assert not (a.ROOT/'configs/industrial/verl_4b_formal_experiment.json').exists()
summary={'status':'four_hard_pass_pending_exact_semantic_review','operation_id':a.OP_ID,'task_ids':a.TASKS,
 'attempted':4,'hard_pass_pending_review':4,'new_admitted_rows':0,'pending_review_rows':17,
 'actual_api_calls':len(actual),'actual_tokens':sum(r['actual_tokens'] for r in actual),'inflight':0,'unknown_usage':0,
 'response_ledger_crosschecks':actual,'checkpoint_checks':checkpoints,
 'deepseek_new_calls_prepared':9,'authentic_calibrations_reused':3,'new_calibration_calls':0,'deepseek_calls_executed':0,
 'deepseek_sum_input_bytes':sum(c['input_bytes'] for c in plan['cases']),'deepseek_max_output_each':8192,
 'deepseek_manifest_sha256':a.sha(review/'manifest.json'),'deepseek_plan_sha256':a.sha(review/'plan.json'),
 'deepseek_row_mapping':source['episodes'],'original_failed10_preserved_not_rerun':True,
 'archive_and_view_unchanged':True,'accepted_for_sft':False,'dev42_started':False,'test_started':False,'sft_started':False,
 'source':{str(Path(__file__).resolve()):a.sha(__file__)}}
a.pilot.write(out/'final_local_audit.json',summary)
print(json.dumps({k:v for k,v in summary.items() if k not in {'response_ledger_crosschecks','checkpoint_checks','deepseek_row_mapping','source'}}))
