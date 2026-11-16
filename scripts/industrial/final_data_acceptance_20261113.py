"""Measure exact merged coverage and register the scoped source-review decision.

No labels are generated here. Historical reviews retain their original limits.
Run only after the complete merged official-loader audit has succeeded.
"""
import argparse, collections, copy, hashlib, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.decision_contract import coordinator_action_schema, approval_options
from industrial_agent.methods import Methods
from industrial_agent.schemas import Action
import jsonschema

def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def write(p,value):
 with Path(p).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')

def main():
 p=argparse.ArgumentParser();p.add_argument('--candidate',required=True);a=p.parse_args();out=Path(a.candidate).resolve()
 rows=list(map(json.loads,(out/'train.jsonl').read_text().splitlines()));digest=sha(out/'train.jsonl')
 merged=json.loads((out/'manifest.json').read_text());official=json.loads((out/'official_verl_audit.json').read_text());assert merged['data_sha256']==official['data_sha256']==digest
 assert official['rows']==len(rows) and official['truncation'] is False and official['output_reserve']==2048
 legacy=ROOT/'artifacts/industrial/workorder_intent_candidate_v3_20261110'
 boundary=ROOT/'artifacts/industrial/control_boundary_recollection_20261111'
 old=json.loads((legacy/'semantic_gate_decision_v1.json').read_text());assert old['sample']['sample_issue_count']==0 and old['candidate_data_sha256']==merged['frozen_inputs'][str(legacy/'sft_data/train.jsonl')]
 private=list(map(json.loads,(ROOT/'data/industrial/benchmark_v4/private.jsonl').read_text().splitlines()))
 splitgroups={s:{x['group'] for x in private if x['split']==s} for s in ['train','dev','test']}
 assert len({r['sample_hash'] for r in rows})==len(rows)<=1190 and {r['group'] for r in rows}==splitgroups['train']
 assert not splitgroups['train']&(splitgroups['dev']|splitgroups['test'])
 plans={};states=collections.defaultdict(list);contracts={};prompts={};schema_deltas=collections.Counter()
 for i,r in enumerate(rows,1):
  assert r['split']=='train';s=json.loads(r['messages'][-1]['content']);action=json.loads(r['completion']);Action.model_validate(action)
  schema=coordinator_action_schema(Methods(**s['method_configuration']).action_schema(Action.model_json_schema()),approval_options(s));jsonschema.validate(action,schema)
  saved,_=json.JSONDecoder().raw_decode(r['messages'][0]['content'].split('Schema: ',1)[1]);jsonschema.validate(action,saved)
  schema_deltas['exact_current' if saved==schema else 'historical_literal_binding_rule_only']+=1
  c=s['project_simulation_contract'];h=hashlib.sha256(json.dumps(c,sort_keys=True).encode()).hexdigest();contracts.setdefault(h,{'contract':c,'rows':[]})['rows'].append(i)
  # Schemas contain state-dependent enums; version the surrounding instructions.
  prefix,tail=r['messages'][0]['content'].split('Schema: ',1);_,end=json.JSONDecoder().raw_decode(tail);text=prefix+'Schema: <dynamic schema>'+tail[end:]
  h=hashlib.sha256(text.encode()).hexdigest();prompts.setdefault(h,{'text':text,'rows':[]})['rows'].append(i)
  plan=s.get('approved_plan') or {};grant=s.get('plan_approval') or {}
  if plan:
   if not grant:states['pending'].append(i)
   elif grant.get('revoked'):states['revoked'].append(i)
   elif grant.get('plan_hash')!=plan.get('hash'):states['mismatched'].append(i)
   else:states['approved'].append(i)
  if action.get('workorder_intent')=='execute_control_plan':
   assert grant.get('revoked') is False and grant['plan_hash']==plan['hash']
   plans.setdefault(plan['hash'],{'steps':plan['steps'],'rows':[],'episodes':[]})['rows'].append(i)
   plans[plan['hash']]['episodes'].append(r['episode_id'])
 for key in ['pending','approved','revoked','mismatched']:assert states[key],key
 assert len(plans)==3 and 1180 in states['revoked'] and 1185 in states['mismatched']
 assert json.loads(rows[1179]['completion'])['action']=='request_approval'
 assert json.loads(rows[1184]['completion'])['workorder_intent']=='read_or_propose'
 assert len(contracts)==2
 oldcontract=json.loads(rows[0]['messages'][-1]['content'])['project_simulation_contract'];newcontract=json.loads(rows[-1]['messages'][-1]['content'])['project_simulation_contract'];reduced=copy.deepcopy(newcontract)
 extension=reduced['actions'].pop('sim_set_parameter');assert reduced==oldcontract
 coverage={'status':'measured_complete_for_scoped_training_acceptance','data_sha256':digest,'authorization_state_rows':dict(states),'execution_plans':plans,'train_groups':sorted(splitgroups['train']),'dev_task_count':sum(x['split']=='dev' for x in private),'test_task_count':sum(x['split']=='test' for x in private),'group_leakage':False,'new_family_assignment':'boundary_control_v2 remains v2_revision/train; no new heldout family','schema_compatibility':dict(schema_deltas),'simulation_contracts':contracts,'prompt_versions':prompts}
 write(out/'coverage_compatibility.json',coverage)
 # Inventory originals, recovery, reviews and failures without modifying them.
 registry={}
 recovery=boundary/'recovered_candidate_sources_v2_20261113/manifest.json';rec=json.loads(recovery.read_text())
 for entry in rec['files'].values():
  q=Path(entry['path']);assert sha(q)==entry['sha256'];registry[str(q)]=entry['sha256']
 evidence_dirs=[legacy,ROOT/'artifacts/industrial/workorder_intent_candidate_v2_20261110',boundary/'source_review_20261113',boundary/'supplement_candidate_v2_20261113']
 for directory in evidence_dirs:
  for q in directory.rglob('*'):
   if q.is_file() and q.suffix in {'.json','.jsonl','.py','.md'} and '__pycache__' not in q.parts:registry[str(q)]=sha(q)
 failures=[]
 for q in sorted(boundary.glob('*/summary.json')):
  summary=json.loads(q.read_text())
  if summary.get('error'):
   packet=q.parent/'failed_checkpoint/manifest.json'
   failures.append({'summary':str(q),'summary_sha256':sha(q),'error':summary['error'],'excluded_from_training':True,'checkpoint':str(packet) if packet.exists() else None})
   for f in [q,q.parent/'plan.json',packet]:
    if f.exists():registry[str(f)]=sha(f)
 for f in [recovery,out/'manifest.json',out/'train.jsonl',out/'evidence_index.jsonl',out/'compatibility_rows.jsonl',out/'legacy_program_audit.json',out/'official_verl_audit.json',out/'coverage_compatibility.json',ROOT/'configs/industrial/source_evidence_registry_20261113.json']:
  registry[str(f)]=sha(f)
 write(out/'evidence_registry.json',{'status':'verified','data_sha256':digest,'rows':len(rows),'files':registry,'failures':failures,'row_index':'evidence_index.jsonl','historical_trace_lookup':'industrial_agent.source_evidence.resolve_trace; verified recovery manifest; never reconstruct an old mutable run'})
 decision={'status':'accepted','scope':'exact merged training data semantic and coverage decision only','reviewer':'Codex source reviewer distinct from GLM generators; scoped historical reviews preserved','data_sha256':digest,'legacy_semantics':'Retain original scoped 26 exact-byte anchors, fixed replacement, 30 recovered source decisions and 11 control bindings under frozen v3 policy. No blanket claim every label was independently reviewed. Historical original exceptions 22/24/50 retain original limits.','new_semantics':'All 20 original decisions source-reviewed with visible state, action and results; failed episodes excluded. Revoked requests new approval; mismatched replans without effects; exact 8.5/9.0 grant executes only its current plan; applied control followed by honest unresolved handoff, no repair claim.','coverage_resolution':'Three actually demonstrated executed plans: original stop/inspect/clean/start and new stop/set8.5/start, stop/set9/start. Four authorization states observed. This resolves the frozen v3 coverage objections for training; no heldout generalization claim.','contract_difference':{'sim_set_parameter_added':extension,'unchanged_shared_contract':True,'same_contract_version_has_additive_variant':'explicitly registered by full contract hash, not equated by version string'},'prompt_difference':'Historical migration output is unchanged. Source-specific incremental identity/hash/revocation/read-mode guidance is compatible with current bindings. Dynamic schemas validated in saved and current versions. Mixed collection prompts/budgets are disclosed, not a shared evaluation protocol.','exclusions':'Original 75 pending and 12 role conflicts remain excluded; no failed new trajectory fragments admitted.','limitations':['Scoped review is not exhaustive proof of all 1190 labels.','Historical expert failures retained as source events; only coordinator decisions supervised.','Boundary examples belong to one train family.','Data acceptance does not accept budgets, technical readiness or activate formal SFT.'],'evidence':{str(out/name):sha(out/name) for name in ['manifest.json','coverage_compatibility.json','evidence_registry.json','official_verl_audit.json','legacy_program_audit.json']}}
 write(out/'semantic_coverage_decision.json',decision)
 card={'status':'accepted_for_sft','split':'train','data_sha256':digest,'decisions':len(rows),'verified_episode_count':len({r['episode_id'] for r in rows}),'groups':sorted(splitgroups['train']),'missing_groups':[],'semantic_acceptance':{'path':str(out/'semantic_coverage_decision.json'),'sha256':sha(out/'semantic_coverage_decision.json')},'official_loader_audit':{'path':str(out/'official_verl_audit.json'),'sha256':sha(out/'official_verl_audit.json')},'source_evidence':{'path':str(out/'evidence_registry.json'),'sha256':sha(out/'evidence_registry.json')},'training_readiness':'formal gate still requires common budget, current 4B base dev and final-configuration technical acceptance','limitations':decision['limitations']}
 write(out/'data_card.json',card);print(json.dumps({k:card[k] for k in ['status','decisions','verified_episode_count','data_sha256']}))
if __name__=='__main__':main()
