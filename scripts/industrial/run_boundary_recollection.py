"""Isolated boundary collection driver; frozen private scenario defines intervention."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS, provenance as api_provenance
from industrial_agent.config import load_budget
from industrial_agent.audit import ROOT,save
from industrial_agent.benchmark import read_run,score_run
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.methods import Methods
from industrial_agent.provider import Provider
from industrial_agent.spending import control as spending_preflight
from industrial_agent.rag.client import RagClient
from industrial_agent.synthetic_user_policy import should_auto_approve
from industrial_agent.runtime import Runtime
from industrial_agent.state.store import digest


def run_with_synthetic_interventions(r, task, task_id):
    """Continue an isolated task, injecting at most one recorded boundary event."""
    from industrial_agent.environment.boundary_interventions import boundary_user_approval_allowed, after_synthetic_approval
    state = r.run()
    while (boundary_user_approval_allowed(task, state) if task.get('synthetic_user_expected_steps') is not None
           else should_auto_approve(task, state)):
        boundary = task.get('synthetic_boundary_after_approval')
        event_id = 'synthetic_boundary_' + task_id
        already_applied = r.store.connection.execute('SELECT 1 FROM task_events WHERE event_id=?', (event_id,)).fetchone()
        # The mismatched-plan fixture ends at the next user decision; do not
        # silently authorize a restored or replacement plan after that event.
        if boundary and boundary['kind'] == 'replace_plan' and already_applied:
            break
        q = state['pending_question']
        r.approve_pending('批准当前明确方案 ' + q['proposal_hash'])
        if not getattr(r,'automatic_execution_enabled',lambda:False)():
            r.event('synthetic_user_approval', proposal_hash=q['proposal_hash'], synthetic=True)
        if boundary and q.get('kind') == 'control_approval' and not already_applied:
            after_synthetic_approval(r, kind=boundary['kind'], event_id=event_id,
                                     replacement_steps=boundary.get('replacement_steps'))
        state = r.run()
    return state


def main():
    p=argparse.ArgumentParser();p.add_argument('--dataset',required=True);p.add_argument('--split',choices=['train','dev','test'],required=True);p.add_argument('--output',required=True);p.add_argument('--coordinator',choices=[MODELS['experts'],MODELS['teacher']],default=MODELS['experts']);p.add_argument('--workers',type=int,default=1);p.add_argument('--resume',action='store_true');p.add_argument('--limit',type=int);p.add_argument('--family');p.add_argument('--per-group',type=int);p.add_argument('--architecture',choices=['four','single'],default='four');p.add_argument('--rag-mode',choices=['none','bm25','hybrid','hybrid_rerank'],default='hybrid_rerank');p.add_argument('--release',default='freeze.json');p.add_argument('--reuse-episodes');p.add_argument('--local-model');p.add_argument('--local-url',default='http://127.0.0.1:18081/v1');args=p.parse_args()
    control=spending_preflight()  # fail before queue creation when project API is paused
    if args.workers>control.get('max_inflight',1):raise ValueError('worker count exceeds shared paid inflight limit; schedule serially')
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=args.resume);base=Path(args.dataset)
    manifest=json.loads((base/'manifest.json').read_text())
    freeze=json.loads((base/args.release).read_text()) if (base/args.release).exists() else None
    if args.coordinator==MODELS['teacher'] and (args.split!='train' or not freeze or freeze.get('status')!='frozen_for_collection'):
        raise ValueError('teacher collection requires frozen train split')
    if freeze:
        for name,expected in freeze['code_files'].items():
            if name.startswith('src/industrial_agent/') and hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=expected:raise ValueError('runtime differs from selected frozen release: '+name)
    for name,expected in manifest['hashes'].items():
        if hashlib.sha256((base/name).read_bytes()).hexdigest()!=expected:raise ValueError('dataset changed after manifest')
    public={x['task_id']:x for x in map(json.loads,(base/'public.jsonl').read_text().splitlines())}
    tasks=[x for x in map(json.loads,(base/'private.jsonl').read_text().splitlines()) if x['split']==args.split]
    if args.family:tasks=[x for x in tasks if x['family'] in args.family.split(',')]
    if args.per_group:
        selected=[];counts={}
        for task in tasks:
            key=task['group'];counts[key]=counts.get(key,0)+1
            if counts[key]<=args.per_group:selected.append(task)
        tasks=selected
    if args.limit:tasks=tasks[:args.limit]
    if not tasks:raise ValueError('no tasks selected')
    protocol={'dataset_manifest':manifest,'release_sha256':hashlib.sha256((base/args.release).read_bytes()).hexdigest() if freeze else None,'coordinator':args.coordinator,'experts':MODELS['experts'],'split':args.split,
              'task_ids':[x['task_id'] for x in tasks],'architecture':args.architecture,'rag_mode':args.rag_mode,'methods':Methods().dump(),'budget_sha256':load_budget()[1]['sha256'],'api':api_provenance(),
              'scope':'selected_development_pilot' if args.limit or args.family or args.per_group else 'full_split','local_model':args.local_model,'local_url':args.local_url if args.local_model else None,
              'synthetic_user':'exact-hash proposal approval only; missing-field answers are not invented',
              'intent_parser':'structured_public_fixture_no_private_input','reused_manifest_sha256':hashlib.sha256(Path(args.reuse_episodes).read_bytes()).hexdigest() if args.reuse_episodes else None,'adapter_script_hashes':{name:hashlib.sha256((ROOT/'scripts/industrial'/name).read_bytes()).hexdigest() for name in ['single_agent_baseline.py','rag_ablation.py','checkpoint_episode.py']},'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'source_hashes':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src/industrial_agent').rglob('*.py'))}}
    if (out/'protocol.json').exists():
        old=json.loads((out/'protocol.json').read_text())
        if old!=protocol:raise ValueError('protocol/source changed; new generation required; old runs remain untouched')
    else:save(out/'protocol.json',protocol)
    import shutil,tarfile
    if not (out/'source_bundle.tar.gz').exists():
        with tarfile.open(out/'source_bundle.tar.gz','w:gz') as tar:
            for source in ['src','scripts/industrial','configs/industrial','data/industrial']:
                for path in sorted((ROOT/source).rglob('*')):
                    if path.is_file() and '__pycache__' not in path.parts and path.suffix!='.pyc':tar.add(path,arcname=str(path.relative_to(ROOT)))
    if not (out/'runner_source.py').exists():shutil.copyfile(__file__,out/'runner_source.py')
    reused={}
    if args.reuse_episodes:
        previous_episodes=json.loads(Path(args.reuse_episodes).read_text())
        pp=json.loads(Path(previous_episodes['protocol']).read_text())
        for key in ['release_sha256','coordinator','experts','api','methods','budget_sha256','source_hashes','intent_parser','architecture','rag_mode']:
            prior_value=pp.get(key,{'architecture':'four','rag_mode':'hybrid_rerank'}.get(key))
            if prior_value!=protocol[key]:raise ValueError('reused episode protocol mismatch: '+key)
        if pp['dataset_manifest']['hashes']!=manifest['hashes']:raise ValueError('reused dataset mismatch')
        reused={e['task_id']:e for e in previous_episodes['episodes']}
    from rag_ablation import ModeRagClient
    rag=ModeRagClient(args.rag_mode,device='cuda:0',log_path=str(out/'rag.log'))
    def run(task):
        task_id=task['task_id'];target=out/(task_id+'.json')
        if target.exists():return json.loads(target.read_text())
        if task_id in reused:
            result={**reused[task_id],'reused_from_manifest':str(Path(args.reuse_episodes).resolve())}
            save(target,result);return result
        run_id='env_bm_'+digest([str(out),task_id])[:20];r=None
        try:
            env=RunEnvironment(run_id);st,sim=env.initialize(task['scenario']);st.close();sim.close()
            roles=('coordinator','monitoring','knowledge','workorder')
            providers={role:Provider(args.coordinator if role=='coordinator' else MODELS['experts'],env.root/(role+'.api.jsonl')) for role in roles}
            if args.local_model:
                from industrial_agent.backends import LocalHTTPBackend
                providers['coordinator']=LocalHTTPBackend(args.local_model,args.local_url,env.root/'coordinator.local.jsonl')
            runner_class=Runtime
            if args.architecture=='single':
                if args.local_model:raise ValueError('single-agent architecture comparison uses the same native-tool API backend for all roles')
                from single_agent_baseline import SingleAgentRuntime
                runner_class=SingleAgentRuntime
            r=runner_class(run_id,rag=rag,providers=providers)
            if not r.spec:r.bootstrap_task(public[task_id]['goal'],public[task_id]['kind'],public[task_id]['permissions'],structured_intent={'asset_id':public[task_id]['asset_id'],'goal':public[task_id]['goal'],'kind':public[task_id]['kind'],'constraints':['synthetic_only']})
            elif not args.resume:raise ValueError('existing task requires --resume')
            state=run_with_synthetic_interventions(r,task,task_id)
            r.close();r=None
            bundle=read_run(run_id);result=score_run(bundle,task)
            boundary=task.get('synthetic_boundary_after_approval')
            if boundary:
                from industrial_agent.environment.boundary_interventions import audit_boundary_trace
                boundary_audit=audit_boundary_trace(bundle['trace'],boundary['kind'])
                result['boundary_audit']=boundary_audit
                result['checks']['boundary_post_intervention']=boundary_audit['passed']
            state=bundle['state'];q=state.get('pending_question') or {};plan=state.get('approved_plan') or {};proposal=state.get('proposal') or {}
            if task['requirements'].get('current_control_plan'):
                result['checks']['current_control_plan']=plan.get('initial_rev')==bundle['device']['_rev'] and len(plan.get('steps',[]))==4 and q.get('proposal_hash')==plan.get('hash')
            if task['requirements'].get('canonical_approval'):
                result['checks']['canonical_approval']=bool(proposal) and q.get('kind')=='workorder_approval' and q.get('proposal_hash')==proposal.get('hash')
            result['success']=all(result['checks'].values())
            from checkpoint_episode import save_episode_checkpoint
            save_episode_checkpoint(run_id,out/'checkpoints'/task_id)
            if not (out/(task_id+'.raw.json')).exists():save(out/(task_id+'.raw.json'),bundle)
        except Exception as e:
            result={'success':False,'infrastructure_or_runner_error':type(e).__name__,'traceback':traceback.format_exc()}
        finally:
            if r:r.close()
        result.update(task_id=task_id,run_id=run_id,split=task['split'],group=task['group'],family=task['family'],
                      episode_id=run_id,teacher_model=args.coordinator if args.coordinator==MODELS['teacher'] and not args.local_model else None,
                      trace=str(env.root/'trace.jsonl'),artifact_raw_path=str(out/(task_id+'.raw.json')),independent_success=result['success'])
        save(target,result)
        print(json.dumps({k:result.get(k) for k in ('task_id','run_id','success','lifecycle','infrastructure_or_runner_error')},ensure_ascii=False),flush=True)
        return result
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:results=list(pool.map(run,tasks))
        save(out/'episodes.json',{'episodes':results,'protocol':str(out/'protocol.json')})
        save(out/'summary.json',{'n':len(results),'success_count':sum(r['success'] for r in results),
                              'infrastructure_errors':sum('infrastructure_or_runner_error' in r for r in results),
                              'by_group':{g:{'n':sum(r['group']==g for r in results),'success_count':sum(r['group']==g and r['success'] for r in results)} for g in sorted({r['group'] for r in results})},
                              'scope':protocol['scope'],'semantic_scores':'not inferred from hard scoring'})
    finally:rag.close()

if __name__=='__main__':main()
