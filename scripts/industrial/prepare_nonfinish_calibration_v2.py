"""Prepare corrected three-case v2 calibration, without network or authorization."""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent import judge_nonfinish_protocol_v2 as protocol
from industrial_agent import judge_review_protocol as common
parser=argparse.ArgumentParser();parser.add_argument('--output');args=parser.parse_args()
base=ROOT/'artifacts/industrial/nonfinish_protocol_20261109';source=ROOT/'data/industrial/nonfinish_remote_calibration_fixtures_20261109.json'
fixtures=json.loads(source.read_text());out=Path(args.output) if args.output else base/'calibration_v2_offline';out.mkdir(parents=True,exist_ok=False);jobs=[];private=[]
if not fixtures.get('synthetic_only') or len(fixtures['cases'])!=3:raise common.EvidenceIntegrityError('unexpected fixture scope')
for i,c in enumerate(fixtures['cases']):
 packet=protocol.build_packet(c['row'],1000+i);facts=protocol.assess(packet);request=protocol.render_request(packet)
 expected=c['expected_verdict_local_only']
 if facts['minimum_disposition']!={'acceptable':'eligible_for_semantic_review','error':'error','uncertain':'uncertain'}[expected]:raise common.EvidenceIntegrityError('fixture condition mismatch')
 if 'expected_verdict_local_only' in request['body']['messages'][1]['content'] or 'minimum_disposition' in request['body']['messages'][1]['content']:raise common.EvidenceIntegrityError('local gold leaked')
 jobs.append({'case_id':'nonfinish_v2_cal_'+str(i),'packet':packet,'request':request})
 private.append({'case_id':i,'fixture_name':c['name'],'expected_verdict':expected,'local_conditions':facts})
(out/'requests.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in jobs))
(out/'local_expected_not_sent.json').write_text(json.dumps(private,ensure_ascii=False,indent=2)+'\n')
oldplan=json.loads((base/'calibration/plan.json').read_text());old=oldplan['cases'][0]['body_sha256'];new=jobs[0]['request']['body_sha256']
if old==new:raise common.EvidenceIntegrityError('new protocol must not replay old body')
report={'protocol':protocol.descriptor(),'fixtures_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
 'case_count':3,'input_reserved_bytes':[x['request']['input_reserved_bytes'] for x in jobs],'max_output_tokens_each':8192,
 'max_cash_reservation_upper_micro_cny':sum(x['request']['input_reserved_bytes']*2+8192*8 for x in jobs),
 'previous_failed_body_sha256':old,'new_first_body_sha256':new,'first_body_changed':True,
 'paid_calls':0,'execution_authorized':False,'remote_validated':False,'old_failed_settlement_preserved':True}
(out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='protocol'},ensure_ascii=False))
