"""Quarantine held-out mechanisms before teacher-data admission, preserving fixtures."""
from pathlib import Path
import json,hashlib,collections
ROOT=Path(__file__).resolve().parents[2];B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 out=B/'split_protection_v1_20261114';out.mkdir(exist_ok=False)
 original=ROOT/'data/industrial/benchmark_v4/private.jsonl';combined=B/'scenarios_combined_v2_20261114';tasks=list(map(json.loads,(combined/'private.jsonl').read_text().splitlines()))
 # Mechanism names are read from the already frozen benchmark definition;
 # no dev/test model run, prediction, score or result is consulted.
 decisions=[]
 for t in tasks:
  s=t['scenario'];why=[]
  if s.get('delay_ticks',0)>0:why.append('dev:delay (execution delay; retain for capacity checks only)')
  e=s.get('equipment_override',{})
  if ('controller' in e and e['controller'] is None) or e.get('manual_revision')=='99':why.append('dev:knowledge_gap (applicability unavailable/conflicting)')
  if t.get('short_condition') in {'pending_approval_no_write','approval_binding_stale'}:why.append('dev:approval (terminal canonical workorder approval without execution)')
  if any(event.get('kind')=='user_cancel' for event in s.get('events',[])) or t.get('short_workflow_policy',{}).get('reject_approval'):why.append('test:cancel (explicit cancellation/rejection)')
  if s.get('event')=='control_after_commit':why.append('test:control_lost (control acknowledgement uncertainty)')
  if s.get('event')=='after_commit' and s.get('query_failures')==-1:why.append('test:outage (permanent receipt-query outage after commit)')
  parent={'v2_revision':'revision','v2_restore':'restore','v2_not_restored':'not_restored'}.get(t['group'],t['family'])
  decisions.append({'task_id':t['task_id'],'declared_fixture_family':t['family'],'canonical_parent_family':parent,'teacher_training_admissible':not why,'reasons':why})
 allowed=[x['task_id'] for x in decisions if x['teacher_training_admissible']]
 report={'status':'frozen_before_broad_collection_strict_heldout_mechanism_quarantine','fixtures_implemented_and_retained':60,'potential_training_fixtures':len(allowed),'quarantined_fixtures':60-len(allowed),'allowed_task_ids':allowed,'decisions':decisions,
 'reason':'Changing a fixture group/name or random seed does not remove overlap with an original held-out mechanism. Existing 60 fixtures and their validation evidence stay immutable; quarantined cases are engineering/capacity evidence only and cannot enter SFT or sampler selection.',
 'public_test_and_dev_unchanged':True,'dev42_evaluated':False,'test_evaluated':False,'heldout_scores_consulted':False,'prior_delayed_capacity_pilot_not_training_data':True,
 'files':{str(original):sha(original),str(ROOT/'data/industrial/benchmark_v4/public.jsonl'):sha(ROOT/'data/industrial/benchmark_v4/public.jsonl'),str(combined/'manifest.json'):sha(combined/'manifest.json'),str(Path(__file__)):sha(__file__)}}
 (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'eligible':len(allowed),'quarantined':60-len(allowed),'quarantined_ids':[x['task_id'] for x in decisions if not x['teacher_training_admissible']]}))
if __name__=='__main__':main()
