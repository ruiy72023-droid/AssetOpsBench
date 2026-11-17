"""Post-stop read-only source/receipt audit for paired original-4B development."""
import argparse,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from local_4b_identity import sha
from industrial_agent.api_sizing import input_bytes

def read(p):return json.loads(p.read_text())
def audit(operation,out):
 p=read(operation/'plan.json');summary=read(operation/'summary.json');cfg=read(operation/'expert_control.json')
 assert summary['plan_sha256']==sha(operation/'plan.json')
 for name,h in p['frozen_files'].items():assert sha(name)==h,name
 g=read(operation/'explicit_user_egress_grant.json');assert g['approved'] and g['plan_sha256']==sha(operation/'plan.json') and g['scope_sha256']==sha(operation/'egress_scope_NOT_AUTHORIZED.json')
 with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
  assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
  ledger={r[0]:{'status':r[1],'actual':r[2],'usage':json.loads(r[3]) if r[3] else None} for r in db.execute('select r.id,r.status,r.actual,o.usage_json from reservations r join operation_accounting o on o.reservation_id=r.id where o.operation_id=?',(p['operation_id'],))}
  historical=db.execute("select count(*) from reservations where actual is null and status not in ('reserved','settling')").fetchone()[0]
 assert all(r['actual'] is not None and r['status'] not in ['reserved','settling'] for r in ledger.values())
 out.mkdir(exist_ok=False);records=[];seen=[];local_tokens=0;files={}
 for i,c in enumerate(p['cases'],1):
  arm=c.get('local_development_arm','thinking' if p.get('coordinator_generation_options',{}).get('enable_thinking') else 'current')
  d=operation/f'case_{i:02d}'
  if not (d/'result.json').exists():records.append({'case':i,'task_id':c['public']['task_id'],'arm':arm,'disposition':'unstarted'});continue
  result=read(d/'result.json');raw=read(d/'raw.json');assert result['raw_sha256']==sha(d/'raw.json');remote=[]
  for role in ['monitoring','knowledge','workorder']:
   log=d/(role+'.api.jsonl')
   if not log.exists():continue
   files[str(log)]=sha(log)
   for e in map(json.loads,log.read_text().splitlines()):
    if e['kind']=='request':
     rid=e['reservation_id'];body=e['payload'];assert body['model']=='glm-5.3-flash' and body['max_tokens']==16384 and body['reasoning_effort']=='max'
     assert input_bytes(body['messages'],body)<=128000
     assert rid in ledger;u=ledger[rid]['usage'];assert u['total_tokens']==u['prompt_tokens']+u['completion_tokens']==ledger[rid]['actual']
     remote.append(rid);seen.append(rid)
  local=d/'coordinator.local.jsonl';nlocal=0;thinking=0
  if local.exists():
   files[str(local)]=sha(local)
   for e in map(json.loads,local.read_text().splitlines()):
    if e['kind']=='local_request':assert e['payload']['enable_thinking']==(arm=='thinking')
    if e['kind']=='local_raw_response':
     v=e['data'];u=v['usage'];t=v['token_provenance'];assert u['total_tokens']==len(t['input_ids'])+len(t['action_ids'])
     assert u['completion_tokens']==len(t['action_ids']) and t['enable_thinking']==(arm=='thinking')
     nlocal+=u['total_tokens'];thinking+=int(t['enable_thinking'])
  local_tokens+=nlocal
  cp=d/'checkpoint/manifest.json'
  if cp.exists():
   m=read(cp)
   for name,h in m['files'].items():assert sha(cp.parent/name)==h,name
   with sqlite3.connect('file:'+str(cp.parent/'state.sqlite')+'?mode=ro',uri=True) as db:
    snapshot=json.loads(db.execute("select snapshot_json from task_snapshots where task_id='task'").fetchone()[0]);assert snapshot==raw['state']
   files[str(cp)]=sha(cp)
  effects=[r for r in raw['device'].get('industrial_operations',{}).values() if r.get('execution_status')=='applied']
  records.append({'case':i,'task_id':c['public']['task_id'],'arm':arm,'phase':c.get('development_phase',p['split']),'success':result['success'],'failed_checks':result['failed_checks'],'outcome':raw['state'].get('outcome'),'disposition':result.get('execution_disposition','complete_quality_failure' if not result['success'] else 'program_pass_pending_semantics'),'expert_requests':len(remote),'expert_tokens':sum(ledger[k]['actual'] for k in remote),'local_tokens':nlocal,'thinking_responses':thinking,'applied_device_effects':[r['action'] for r in effects],'independent_semantic_review':'not_authorized_not_done'})
  for name in ['result.json','raw.json']:files[str(d/name)]=sha(d/name)
 assert len(seen)==len(set(seen))==len(ledger) and set(seen)==set(ledger)
 assert len(seen)<=1080 and sum(r['actual'] for r in ledger.values())<=11520000
 files[str(Path(__file__).resolve())]=sha(Path(__file__).resolve())
 for name in ['plan.json','summary.json','explicit_user_egress_grant.json','started.json']:files[str(operation/name)]=sha(operation/name)
 report={'status':'settled_source_usage_audit_no_training_admission','operation_id':p['operation_id'],'results':records,'external_requests':len(seen),'external_known_tokens':sum(r['actual'] for r in ledger.values()),'local_tokens':local_tokens,'new_unknown':0,'inflight':0,'historical_unknown_separate':historical,'frozen_source_files_verified':len(p['frozen_files']),'new_training_rows':0,'formal_baseline_started':True,'sft_grpo_test_started':False,'full_split_success_rate_available':summary['full_split_success_rate_available'],'program_pass_candidates':sum(bool(r.get('success')) for r in records),'independent_semantic_review':'not_authorized_not_done','source_files':files}
 (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ['results','source_files']},ensure_ascii=False))
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('operation',type=Path);a.add_argument('--out',type=Path,required=True);v=a.parse_args();audit(v.operation.resolve(),v.out.resolve())
