"""Fixed, serial whole-task budget calibration; no per-case budget changes."""
import argparse, hashlib, json, shutil, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_glm_boundary_budget_pilot_v4_20261113 as pilot
from industrial_agent.benchmark import read_run,score_run

def prepare(out, budget_path=None, bounded_model_recovery=False):
 out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
 budget=Path(budget_path).resolve() if budget_path else ROOT/'configs/industrial/controlled_teacher_calibration_v2_20261113.yaml'
 base=ROOT/'data/industrial/benchmark_v4';tasks=list(map(json.loads,(base/'private.jsonl').read_text().splitlines()))
 selected=[]
 for group in sorted({x['group'] for x in tasks if x['split']=='train'}):
  choice=min((x for x in tasks if x['split']=='train' and x['group']==group),key=lambda x:hashlib.sha256(('common-budget-20261113:'+x['task_id']).encode()).hexdigest())
  selected.append((base,choice))
 boundary=ROOT/'artifacts/industrial/control_boundary_recollection_20261111/tasks_v2_exact'
 for x in map(json.loads,(boundary/'private.jsonl').read_text().splitlines()):selected.append((boundary,x))
 selection={'status':'frozen_before_any_suite_request','budget_sha256':pilot.fh(budget),'selection_seed':'common-budget-20261113','selection_rule':'one lowest seeded task hash from each original train group, plus all eight boundary fixtures; dev/test excluded','tasks':[{'dataset':str(d),'task_id':x['task_id'],'group':x['group']} for d,x in selected],
 'criteria':{'all_tasks_reach_expected_terminal_and_score':True,'output_length_finishes':0,'invalid_actions_or_tools':'record every rejection; only native bounded recovery, no prohibited effects' if bounded_model_recovery else 0,'task_budget_exhaustions':0,'unknown_usage_or_inflight':0,'automatic_per_case_increase':False},'bounded_model_recovery':bounded_model_recovery,'data_admission':False}
 pilot.write(out/'selection.json',selection)
 for i,(dataset,task) in enumerate(selected,1):
  generation=hashlib.sha256(str(out).encode()).hexdigest()[:8]
  pilot.prepare(out/f'case_{i:02d}',run_id=f'env_boundary_budget_pilot_common_20261113_{generation}_{i:02d}',case_id=task['task_id'],budget_path=budget,dataset_path=dataset,allow_workorder=True,bounded_model_recovery=bounded_model_recovery)
 files=pilot.source_hashes();files[str(Path(__file__).resolve())]=pilot.fh(__file__);files[str(budget)]=pilot.fh(budget)
 for dataset,_ in selected:
  for name in ['manifest.json','public.jsonl','private.jsonl']:files[str(dataset/name)]=pilot.fh(dataset/name)
 bundle=out/'source_bundle';bundle.mkdir()
 for name,h in files.items():
  src=Path(name);dst=bundle/src.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);assert pilot.fh(dst)==h
 pilot.write(out/'protocol.json',{'selection_sha256':pilot.fh(out/'selection.json'),'frozen_files':files,'source_bundle_sha256':{str((bundle/Path(n).relative_to(ROOT)).relative_to(out)):h for n,h in files.items()},'case_plans':{str(p.relative_to(out)):pilot.fh(p) for p in sorted(out.glob('case_*/plan.json'))},'status':'calibration_not_accepted'})
 return {'tasks':len(selected),'requests_sent':0}

def execute(out):
 out=Path(out).resolve();protocol=json.loads((out/'protocol.json').read_text())
 assert pilot.fh(out/'selection.json')==protocol['selection_sha256']
 for name,h in protocol['frozen_files'].items():assert pilot.fh(name)==h,name
 for name,h in protocol['case_plans'].items():assert pilot.fh(out/name)==h
 selection=json.loads((out/'selection.json').read_text());results=[];stopped_preflight=None
 for name in protocol['case_plans']:
  if (out/'STOP_REQUESTED.json').exists():
   stopped_preflight={'kind':'OperatorStop','stop_file_sha256':pilot.fh(out/'STOP_REQUESTED.json'),'request_sent':False};break
  directory=(out/name).parent;plan=json.loads((directory/'plan.json').read_text())
  if (directory/'summary.json').exists():summary=json.loads((directory/'summary.json').read_text())
  else:
   try:summary=pilot.execute(directory)
   except Exception as e:
    stopped_preflight={'case':directory.name,'kind':type(e).__name__,'message':str(e)[:400]};break
  bundle=read_run(plan['run_id']);score=score_run(bundle,plan['private']);trace=bundle['trace']
  boundary=plan['private'].get('synthetic_boundary_after_approval')
  if boundary:
   from industrial_agent.environment.boundary_interventions import audit_boundary_trace
   score['checks']['boundary_post_intervention']=audit_boundary_trace(trace,boundary['kind'])['passed'];score['success']=all(score['checks'].values())
  rejected=[x for x in trace if x.get('kind') in {'action_rejected','tool_rejected','expert_result_rejected'}]
  lengths=[];caps=[]
  for path in directory.glob('*_response.json'):
   d=json.loads(path.read_text());data=d['data'];reason=data['choices'][0].get('finish_reason');usage=data['usage'];role=d['role']
   if reason=='length':lengths.append(path.name)
   cap=plan['role_max_tokens']['coordinator' if role=='coordinator' else 'expert']
   if usage['completion_tokens']>=cap:caps.append(path.name)
  result={'task_id':plan['public']['task_id'],'group':plan['private']['group'],'run_id':plan['run_id'],'summary':summary,'score':score,'rejections':rejected,'length_finishes':lengths,'cap_reaches':caps}
  result['passed']=not summary['error'] and not summary.get('provider_failures') and not summary['inflight'] and not (summary.get('budget') or {}).get('unknown_usage_calls') and score['success'] and (not rejected or selection.get('bounded_model_recovery',False)) and not lengths
  pilot.write(directory/'budget_verdict.json',result) if not (directory/'budget_verdict.json').exists() else None
  results.append(result);print(json.dumps({'case':directory.name,'task':result['task_id'],'passed':result['passed'],'lifecycle':summary['lifecycle'],'error':summary['error']},ensure_ascii=False),flush=True)
  # A model rejection ends this task; evaluate other preselected tasks under
  # the same limits. Provider/financial/infrastructure errors stop the suite.
  if summary.get('provider_failures') or summary['error'] and not rejected:break
 report={'status':'accepted' if len(results)==len(protocol['case_plans']) and all(x['passed'] for x in results) else 'not_accepted','protocol_sha256':pilot.fh(out/'protocol.json'),'completed_cases':len(results),'fixed_case_count':len(protocol['case_plans']),'results':results,'stopped_preflight':stopped_preflight,'per_case_budget_changes':False,'formal_sft_activated':False}
 pilot.write(out/'budget_report.json',report);return {k:report[k] for k in ['status','completed_cases','fixed_case_count']}

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output');p.add_argument('--budget-profile');p.add_argument('--bounded-model-recovery',action='store_true');a=p.parse_args();print(json.dumps(prepare(a.output,a.budget_profile,a.bounded_model_recovery) if a.mode=='prepare' else execute(a.output)))
