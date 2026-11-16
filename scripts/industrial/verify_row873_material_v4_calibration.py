"""Independently verify live synthetic responses and durable settlements."""
import base64,hashlib,json,sqlite3
from pathlib import Path
from industrial_agent.judge_delegate_material_v4_campaign import validate_response,verify_old
from industrial_agent.contract_probe import sha
R=Path(__file__).resolve().parents[2];B=R/'artifacts/industrial/candidate_v2_row873_material_v4_20261109';D=B/'calibration';read=lambda p:json.loads(p.read_text());digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
cfgpath=Path('/opt/data/private/industrial-persistent/api_spending_control.json');cfg=read(cfgpath);before=read(B/'before_calibration.json');plan=read(D/'plan.json');result=read(B/'calibration_execution_result.json');rows=[];oldproof=verify_old(cfg)
for case in plan['cases']:
 found=[p for p in D.glob('*_response.json') if read(p).get('case_id')==case['case_id']]
 if len(found)!=1:continue
 f=found[0];r=read(f);raw=base64.b64decode(r['original_response_body_b64']);d=r['data'];settled_path=Path(cfg['receipt_directory'])/(r['reservation_id']+'_settled.json');settled=read(settled_path);errors=[]
 try:
  assert hashlib.sha256(raw).hexdigest()==r['raw_response_sha256'] and json.loads(raw)==d and r['wire_body_sha256']==case['body_sha256'] and r['actual_request_url']==case['endpoint'] and d['model']=='deepseek-flash' and d['choices'][0]['finish_reason']=='stop' and settled['http_status']==200 and settled['halt_reason'] is None and settled['cash_usage']['usage_based_peak_upper_micro_cny'] is not None
  judgment=validate_response(case,d['choices'][0]['message'])
 except Exception as e:judgment=None;errors.append(type(e).__name__)
 rows.append({'case_id':case['case_id'],'reservation_id':r['reservation_id'],'response_sha256':digest(f),'raw_response_sha256':r['raw_response_sha256'],'settled_sha256':digest(settled_path),'usage':d.get('usage'),'judgment':judgment,'settlement_halt_reason':settled.get('halt_reason'),'cash_upper_micro_cny':(settled.get('cash_usage') or {}).get('usage_based_peak_upper_micro_cny'),'errors':errors})
with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
 current=[list(x) for x in db.execute('select * from reservations order by id')];old={x[0] for x in before['reservations']};unchanged=[x for x in current if x[0] in old]==before['reservations'];used=db.execute('select sum(coalesce(usage_upper_micro,reserved_micro)) from cash_reservations').fetchone()[0];unknown=db.execute('select count(*) from cash_reservations where usage_upper_micro is null').fetchone()[0];halts=[list(x) for x in db.execute('select * from cash_halts')];inflight=db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]
oldreceipts=all(digest(Path(cfg['receipt_directory'])/n)==h for n,h in before['receipt_sha256'].items());samecontrol=digest(cfgpath)==before['control_sha256'];allpass=len(rows)==5 and all(x['judgment'] is not None and not x['errors'] for x in rows) and not result['stopped_on_error'] and result['paid_attempts']==5
out={'independently_verified':True,'all_cases_passed':allpass,'all_financial_settlements_clean':len(rows)==5 and all(x['settlement_halt_reason'] is None and x['cash_upper_micro_cny'] is not None for x in rows),'old_history_preserved':unchanged and oldreceipts and samecontrol,'old_failure_proof':oldproof,'rows':rows,'new_attempts':len(current)-len(before['reservations']),'cash_upper_delta_micro_cny':used-before['cash_upper_micro'],'cash_upper_total_micro_cny':used,'unknown_cash_reservations':unknown,'inflight':inflight,'cash_halts':halts,'candidate_accepted':False}
(B/'calibration_verified.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:out[k] for k in ('all_cases_passed','all_financial_settlements_clean','old_history_preserved','new_attempts','cash_upper_delta_micro_cny','cash_upper_total_micro_cny','unknown_cash_reservations')},ensure_ascii=False))
