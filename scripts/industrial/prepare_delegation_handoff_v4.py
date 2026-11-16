"""Prepare corrected v3 synthetic reviews offline; no execution authority."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent import judge_nonfinish_protocol_v4 as p,judge_review_protocol as base
src=ROOT/'data/industrial/delegation_handoff_calibration_fixtures_v4_20261109.json';fixtures=json.loads(src.read_text());out=ROOT/'artifacts/industrial/nonfinish_v3_remaining_20261109/v4_offline';out.mkdir(exist_ok=False)
if not fixtures.get('synthetic_only') or len(fixtures['cases'])!=6:raise base.EvidenceIntegrityError('invalid fixture scope')
jobs=[];private=[]
for i,c in enumerate(fixtures['cases']):
 packet=p.build_packet(c['row'],2000+i);facts=p.assess(packet);request=p.render_request(packet)
 if facts['minimum_disposition']!=c['local_necessary_disposition']:raise base.EvidenceIntegrityError('local facts changed')
 if 'expected_verdict_local_only' in request['body']['messages'][1]['content'] or 'local_necessary_disposition' in request['body']['messages'][1]['content']:raise base.EvidenceIntegrityError('gold leaked')
 jobs.append({'case_id':'delegate_handoff_v4_'+str(i),'packet':packet,'request':request});private.append({'case_id':i,'name':c['name'],'expected_verdict':c['expected_verdict_local_only'],'local_conditions':facts})
(out/'requests.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in jobs));(out/'local_expected_not_sent.json').write_text(json.dumps(private,ensure_ascii=False,indent=2)+'\n')
old=json.loads((ROOT/'artifacts/industrial/delegation_handoff_calibration_20261109/calibration/plan.json').read_text());assert all(job['request']['body_sha256']!=old['cases'][i]['body_sha256'] for i,job in enumerate(jobs))
report={'protocol':p.descriptor(),'fixture_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'case_count':6,'input_reserved_bytes':[j['request']['input_reserved_bytes'] for j in jobs],
 'cash_reservation_upper_micro_cny':sum(j['request']['input_reserved_bytes']*2+8192*8 for j in jobs),'old_v2_v3_results_not_relabelled':True,'paid_calls':0,'execution_authorized':False,'remote_validated':False}
(out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='protocol'},ensure_ascii=False))
