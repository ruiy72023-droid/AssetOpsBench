"""Prepare a three-task successor locally; no execution or HTTP mode exists."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_glm_accounting_only_20261114 as pilot
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from industrial_agent.coordinator_revision_guidance_20261116 import revision_guidance

ROOT=Path(__file__).resolve().parents[2]
ORIGINAL=Path('/opt/data/private/AssetOpsBench')
PARENT=ORIGINAL/'artifacts/industrial/execution_20261116/expansion'
OUT=ORIGINAL/'artifacts/industrial/execution_20261116/three_case_revision'
TASKS=['diversity_train_09','short_train_27','diversity_train_23']

def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 with Path(p).open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')

def prepare():
 assert not OUT.exists(),'Preserve prepared revision'
 manifest=read(PARENT/'manifest.json')
 for path,digest in manifest['files'].items():assert sha(path)==digest,path
 OUT.mkdir()
 files={str(Path(__file__).resolve()):sha(__file__)}
 source=pilot.source_hashes()
 files.update(source)
 paths=[ROOT/'src/industrial_agent/runtime.py',ROOT/'src/industrial_agent/workorder_delegation.py',
  ROOT/'src/industrial_agent/coordinator_revision_guidance_20261116.py',
  ROOT/'src/industrial_agent/efficiency.py',
  ROOT/'tests/industrial/test_three_case_revision_20261116.py',
  ROOT/'tests/industrial/test_workorder_delegation_semantics.py',
  OUT.parent/'three_case_revision_combined_tests.xml',PARENT/'batch04_failure_cause_analysis.json',
  PARENT/'batch_04/episode_review_dispositions.json']
 for path in paths:files[str(path)]=sha(path)
 changes=[]
 cases=[]
 for i,task in enumerate(TASKS,1):
  old=PARENT/'batch_04'/task
  prior=read(old/'plan.json')
  assert prior['source_sha256']!=source
  for path in [old/'plan.json',old/'verdict.json',old/'checkpoint/trace.jsonl']:
   files[str(path)]=sha(path)
  directory=OUT/task;directory.mkdir()
  plan=copy.deepcopy(prior)
  run='env_revision3_20261116_%02d'%i
  plan.update(run_id=run,task_scope='/opt/industrial-runtime/runs/'+run+'/state.sqlite#task#1',
   source_sha256=source,operator_stop_path=str(OUT/'STOP_REQUESTED.json'),
   authorization='PREPARED ONLY: user requested isolated fixes and offline verification; no activation grant generated.',
   scope='Successor of a recorded failed/held condition; same original task, not an independent new mechanism.')
  changed={k for k in prior if prior[k]!=plan[k]}
  assert changed=={'run_id','task_scope','source_sha256','operator_stop_path','authorization','scope'}
  assert plan['public']==prior['public'] and plan['private']==prior['private']
  write(directory/'plan_NOT_ACTIVATED.json',plan)
  files[str(directory/'plan_NOT_ACTIVATED.json')]=sha(directory/'plan_NOT_ACTIVATED.json')
  reasons={'diversity_train_09':'negative-modal text guard false positive; actual old score preserved',
   'short_train_27':'finish chosen with unknown operation; improve generic bounded verification/handoff guidance',
   'diversity_train_23':'one long-identifier instruction violation; all19 old decisions remain held'}
  cases.append({'task_id':task,'group':prior['private']['group'],'parent_run_id':prior['run_id'],
   'successor_run_id':run,'directory':str(directory),'old_failure_or_hold_reason':reasons[task],
   'all_three_receive_same_revised_runtime_and_guidance':True,'models':plan['models'],
   'max_calls':plan['max_calls'],'unchanged_public_private_budget':True,'metadata_deltas':sorted(changed),
   'whole_episode_source_and_independent_review_required':True,'attempts_allowed':1,'requests_sent':0})
 # Replay only the rejected saved delegation, never the old environment effects.
 trace=[json.loads(l) for l in (PARENT/'batch_04/diversity_train_09/checkpoint/trace.jsonl').read_text().splitlines()]
 state=None;replayed=0
 for event in trace:
  if event['kind']=='coordinator_input':state=json.loads(event['messages'][-1]['content'])
  elif event['kind']=='coordinator_output':
   action=Action.model_validate(json.loads(event['message']['content']))
   if action.state_version==36:
    binding=validate_delegation(state,action)
    assert binding['intent']=='read_or_propose' and binding['proposal_id'] is None
    assert state['plan_approval']['revoked'] is True
    replayed+=1
 assert replayed==1
 assert sha(ROOT/'src/industrial_agent/efficiency.py')==sha(ORIGINAL/'src/industrial_agent/efficiency.py')
 write(OUT/'offline_readiness.json',{'passed':True,'scope':'software and protocol preparation only; no model output or teacher demonstration',
  'targeted_tests':61,'original_guard_negative_phrase_replayed_pass':True,
  'no_progress_implementation_and_limit_unchanged':True,'handoff_reachable_on_visits':[1,2,3],
  'old_unknown_operation_still_cannot_finish':True,
  'revised_guidance_contains_task_ids_or_private_answers':False,
  'new_api_calls':0,'old_failed_test_report_preserved':'three_case_revision_tests.xml',
  'old_fixture_failure':'31 errors depended on missing historical /opt/industrial-runtime traces; unit fixtures now verify frozen request hashes and original data rows, without recreating teacher provenance'})
 files[str(OUT/'offline_readiness.json')]=sha(OUT/'offline_readiness.json')
 write(OUT/'protocol.json',{'schema':'three_case_revision_local_preparation_v1','cases':cases,
  'original_campaign_and_scores_unchanged':True,'new_runtime_isolated':str(ROOT),
  'prompt_guidance':revision_guidance(explicit_unknown=True),
  'required_before_online':['finish original seven batches and required quota follow-up dispositions',
   'freeze revision commit and recheck source hashes','bind actual model data-egress grant if required',
   'prepare actual accounting and once-only execution adapter'],
  'admission':'Complete actual episode, trace/input/action/receipt checks, independent semantic review; preserve all old attempts; do not edit old actions or count retry as new mechanism.',
  'teacher_endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions',
  'review_endpoint':'https://api.deepseek.com/chat/completions','review_model':'deepseek-flash',
  'automatic_retry':False,'requests_sent':0,'accepted_for_training':False})
 files[str(OUT/'protocol.json')]=sha(OUT/'protocol.json')
 write(OUT/'manifest.json',{'schema':'three_case_revision_prepared_sources_v1','files':files,
  'cases':3,'new_api_calls':0,'online_activated':False,'training_rows_added':0})
 return {'prepared_cases':3,'offline_readiness':True,'requests_sent':0,'online_activated':False}

def check():
 m=read(OUT/'manifest.json')
 for p,h in m['files'].items():assert sha(p)==h,p
 return {'checked_files':len(m['files']),'cases':3,'requests_sent':0,'online_activated':False}

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','check']);a=p.parse_args()
 print(json.dumps(prepare() if a.mode=='prepare' else check(),ensure_ascii=False))
