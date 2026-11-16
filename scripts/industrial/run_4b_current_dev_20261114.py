"""Original dev42, verified local 4B coordinator and scoped GLM experts.

Prepare only after a common budget is accepted. The same frozen protocol and driver must be used for later adapter
evaluation, with an explicitly recorded change of model/adapter identity.
Test execution requires a method selection manifest frozen after dev selection.
"""
import argparse, fcntl, json, os, shutil, sqlite3, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
import run_glm_boundary_budget_pilot_v7_20261114 as pilot
from local_4b_identity import REVISION, sha, version


def prepare(out, budget_report, adapter=None, split='dev', selection_manifest=None, context_profile=None):
    out=Path(out).resolve();report_path=Path(budget_report).resolve()
    report=json.loads(report_path.read_text())
    if report.get('status')!='accepted' or report.get('completed_cases')!=report.get('fixed_case_count'):
        raise ValueError('common whole-task budget has not passed')
    calibration=report_path.parent
    protocol=json.loads((calibration/'protocol.json').read_text())
    assert sha(calibration/'protocol.json')==report['protocol_sha256']
    for name,h in protocol['frozen_files'].items():assert sha(name)==h,name
    plans=[json.loads((calibration/name).read_text()) for name in protocol['case_plans']]
    budget=Path(plans[0]['budget_path']);assert all(x['budget_sha256']==sha(budget) for x in plans)
    dataset=ROOT/'data/industrial/benchmark_v4'
    manifest=json.loads((dataset/'manifest.json').read_text())
    for name,h in manifest['hashes'].items():assert sha(dataset/name)==h
    private=list(map(json.loads,(dataset/'private.jsonl').read_text().splitlines()))
    public={x['task_id']:x for x in map(json.loads,(dataset/'public.jsonl').read_text().splitlines())}
    assert split in {'dev','test'}
    selected=[x for x in private if x['split']==split];assert len(selected)==42
    assert not {x['task_id'] for x in selected}&{x['task_id'] for x in private if x['split']!=split}
    if split=='test' and not selection_manifest:raise ValueError('test is reserved until method selection is frozen')
    out.mkdir(parents=True,exist_ok=False)
    original=Path('/opt/data/private/industrial-persistent/api_spending_control.json')
    cfg=json.loads(original.read_text());assert cfg['paid_api_enabled'] is False
    request_cap=plans[0]['max_input_bytes'];assert all(x['max_input_bytes']==request_cap for x in plans)
    assert type(request_cap) is int and request_cap in {64000,96000}
    cfg.update(paid_api_enabled=True,allowed_models=['glm-5.3-flash'],max_inflight=1,max_input_bytes=request_cap)
    generation=sha_bytes(str(out))[:12];cases=[]
    for i,t in enumerate(selected,1):
        run_id=f'env_4b_current_{split}_{generation}_{i:02d}'
        cases.append({'public':public[t['task_id']],'private':t,'run_id':run_id,
                      'task_scope':str(Path('/opt/industrial-runtime/runs')/run_id/'state.sqlite')+'#task#1'})
    baseline=json.loads((ROOT/'artifacts/industrial/control_boundary_recollection_20261111/recovery_fence_baseline.json').read_text())
    expires=int(time.time())+24*3600
    policy={'status':'accepted_for_exact_new_pilot','old_identities_complete':False,'historical_replay_permitted':False,
            'allowed_models':['glm-5.3-flash'],'batch':cfg['batch_id'],'expires_unix':expires,
            'historical_receipt_set_sha256':baseline['historical_receipt_set_sha256'],
            'historical_reservation_rows_sha256':baseline['historical_reservation_rows_sha256'],
            'allowed_exact_scopes':[{'model':'glm-5.3-flash','purpose':pilot.PURPOSE,
                'request_scope':str(Path('/opt/industrial-runtime/runs')/c['run_id']/(role+'.api.jsonl')),
                'task_scope':c['task_scope']} for c in cases for role in pilot.ROLES if role!='coordinator']}
    pilot.write(out/'scope_policy.json',policy)
    cfg['recovered_scope_policy']={'path':str(out/'scope_policy.json'),'sha256':sha(out/'scope_policy.json')}
    pilot.write(out/'expert_control.json',cfg)
    from freeze_4b_retrieval_inputs_20261113 import inputs
    retrieval=inputs();files=pilot.source_hashes();files.update(retrieval['files'])
    profile_path=Path(context_profile or ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json').resolve()
    profile=json.loads(profile_path.read_text())
    for p in [Path(__file__),ROOT/'scripts/industrial/serve_local_coordinator.py',ROOT/'scripts/industrial/local_4b_identity.py',profile_path,budget,report_path,calibration/'protocol.json',dataset/'manifest.json',dataset/'public.jsonl',dataset/'private.jsonl']:
        files[str(p)]=sha(p)
    import yaml
    budget_config=yaml.safe_load(budget.read_text())
    assert profile['context']==49152 and profile['base_revision']==REVISION
    assert profile['output_reserve']==budget_config['generation']['coordinator_max_new_tokens']
    descriptor={'runtime_source_sha256':files.copy(),'rag_mode':'hybrid_rerank',
                'coordinator_max_tokens':budget_config['generation']['coordinator_max_new_tokens'],
                'expert_max_tokens':budget_config['generation']['expert_max_new_tokens'],
                'summary_max_tokens':budget_config['generation']['summary_max_new_tokens'],
                'context':49152,'context_profile_sha256':sha(profile_path),'output_reserve':profile['output_reserve'],
                'enable_thinking':False,'temperature':0,'seed':73,
                'recovery':'native bounded recovery; no provider retries; no per-task expansion',
                'synthetic_user':'public fixture intent and exact-hash approvals only',
                'selection':'full original split of 42, no filtering or reuse'}
    protocol_sha=sha_bytes(json.dumps(descriptor,sort_keys=True))
    model='Qwen3-4B:'+Path(adapter).name if adapter else 'Qwen3-4B:base'
    policy_version=version(adapter)
    if split=='test':
        selection=json.loads(Path(selection_manifest).read_text())
        assert selection['status']=='method_frozen_before_test' and selection['evaluation_protocol_sha256']==protocol_sha
        assert policy_version in selection['allowed_test_policy_versions']
        files[str(Path(selection_manifest).resolve())]=sha(selection_manifest)
    if adapter:
        for p in sorted(Path(adapter).resolve().glob('adapter*')):
            if p.is_file():files[str(p)]=sha(p)
    bundle=out/'source_bundle';bundle.mkdir()
    for name,h in files.items():
        source=Path(name)
        relative=source.relative_to(ROOT) if source.is_relative_to(ROOT) else Path('external')/str(source).lstrip('/')
        dest=bundle/relative;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,dest);assert sha(dest)==h
    plan={'status':'frozen_before_requests','model':model,'revision':REVISION,'policy_version':policy_version,
          'model_kind':'sft_adapter' if adapter else 'untrained_base','adapter':str(Path(adapter).resolve()) if adapter else None,
          'split':split,'scope':f'original_full_{split}42','test_tasks_evaluated':0,'cases':cases,
          'evaluation_protocol':descriptor,'evaluation_protocol_sha256':protocol_sha,'context_profile':str(profile_path),
          'common_budget_report':str(report_path),'budget_path':str(budget),'budget_sha256':sha(budget),
          'frozen_files':files,'original_control_sha256':sha(original),'rag_mode':'hybrid_rerank','retrieval_inputs':retrieval,
          'tool_argument_validation':budget_config['generation'].get('tool_argument_validation'),'max_input_bytes':request_cap,'max_calls':plans[0]['max_calls'],'reservation_limit':plans[0]['reservation_limit'],'expires_unix':expires,'formal_sft':False,
          'quality_acceptance':'Record actual score; no minimum base success rate is required.',
          'execution_rules':'Runtime with normal bounded recovery, exact-hash synthetic approvals, public structured intent only. No per-task overrides.',
          'expert_authorization':'Previously confirmed enterprise GLM entitlement; exact scopes only; ordinary API switch remains paused.'}
    pilot.write(out/'plan.json',plan)
    return {'status':plan['status'],'tasks':len(cases),'requests_sent':0}


def sha_bytes(value):
    import hashlib
    return hashlib.sha256(value.encode()).hexdigest()


def execute(out):
    import httpx
    from industrial_agent.config import load_budget
    from industrial_agent.backends import LocalHTTPBackend
    from industrial_agent.benchmark import read_run,score_run
    from industrial_agent.environment.run import RunEnvironment
    from industrial_agent.runtime import Runtime
    from industrial_agent.spending import require_task_envelope,release_task_envelope
    from industrial_agent.spending_reconciliation import require_financial_clearance
    from run_boundary_recollection import run_with_synthetic_interventions
    from rag_ablation import ModeRagClient
    from checkpoint_episode import save_episode_checkpoint
    out=Path(out).resolve();plan=json.loads((out/'plan.json').read_text())
    assert time.time()<plan['expires_unix'],'exact expert authorization expired'
    for name,h in plan['frozen_files'].items():assert sha(name)==h,name
    assert sha('/opt/data/private/industrial-persistent/api_spending_control.json')==plan['original_control_sha256']
    assert not (out/'started.json').exists(),'no automatic replay or resume'
    with httpx.Client(trust_env=False,timeout=30) as client:health=client.get('http://127.0.0.1:18081/health').json()
    assert health['ready'] and health['model']==plan['model'] and health['revision']==REVISION
    assert health['policy_version']==plan['policy_version']
    assert health['attention']=='flash_attention_2' and health['context']==49152
    assert health['context_profile']==json.loads(Path(plan['context_profile']).read_text())
    assert health['context_profile']['output_reserve']==plan['evaluation_protocol']['coordinator_max_tokens']
    pilot.write(out/'server_identity.json',health)
    cfg=json.loads((out/'expert_control.json').read_text())
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        assert db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]==0
        require_financial_clearance(db,cfg)
        for name,h in db.execute('select filename,sha256 from receipt_hashes'):assert sha(Path(cfg['receipt_directory'])/name)==h
    os.environ['INDUSTRIAL_BUDGET_PROFILE']=plan['budget_path']
    os.environ['INDUSTRIAL_RAG_CONFIG']=plan['retrieval_inputs']['profile_path']
    os.environ['INDUSTRIAL_API_SPENDING_CONTROL']=str(out/'expert_control.json')
    budget,_=load_budget();results=[]
    lockpath=Path(cfg['ledger_path']).parent/'boundary_budget_pilot.lock'
    with lockpath.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pilot.write(out/'started.json',{'plan_sha256':sha(out/'plan.json'),'time':time.time()})
        rag=ModeRagClient('hybrid_rerank',device='cuda:0',log_path=str(out/'rag.log'))
        try:
            expected=plan['retrieval_inputs']
            assert rag.metadata['corpus_hash']==expected['corpus_sha256']
            assert rag.metadata['profile_source']['sha256']==sha(expected['profile_path'])
            assert all(rag.metadata['models'][key]==value for key,value in expected['models'].items())
            pilot.write(out/'rag_metadata.json',rag.metadata)
            for i,case in enumerate(plan['cases'],1):
                directory=out/f'case_{i:02d}';directory.mkdir()
                scoped={**plan,**case,'role_max_tokens':{'coordinator':budget['generation']['coordinator_max_new_tokens'],'expert':budget['generation']['expert_max_new_tokens']}}
                env=RunEnvironment(case['run_id']);assert not env.root.exists()
                require_task_envelope(budget,task_scope=case['task_scope'])
                r=None;error=None
                try:
                    store,sim=env.initialize(case['private']['scenario']);store.close();sim.close()
                    providers={role:pilot.ScopedProvider(role,env.root/(role+'.api.jsonl'),cfg,scoped,directory) for role in pilot.ROLES if role!='coordinator'}
                    providers['coordinator']=LocalHTTPBackend(plan['model'],'http://127.0.0.1:18081/v1',env.root/'coordinator.local.jsonl',summary_max_tokens=budget['generation']['summary_max_new_tokens'])
                    r=Runtime(case['run_id'],rag=rag,providers=providers)
                    pub=case['public'];r.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
                    assert r.meter.task_scope==case['task_scope']
                    r.meter.remote_envelope_checked=True;r.meter.envelope_control=cfg
                    run_with_synthetic_interventions(r,case['private'],pub['task_id'])
                except Exception as e:
                    error={'kind':type(e).__name__,'message':str(e)[:500]}
                finally:
                    if r:r.close()
                    with sqlite3.connect(cfg['ledger_path']) as db:
                        inflight=db.execute("select count(*) from reservations where status in ('reserved','settling')").fetchone()[0]
                        owner=db.execute('select status from task_envelopes where batch=? and scope=?',(cfg['batch_id'],case['task_scope'])).fetchone()
                    if not inflight and owner and owner[0]=='active':release_task_envelope(cfg,case['task_scope'])
                raw=read_run(case['run_id']);pilot.write(directory/'raw.json',raw)
                provider_failures=[]
                for role in pilot.ROLES:
                    path=env.root/(role+('.local.jsonl' if role=='coordinator' else '.api.jsonl'))
                    if path.exists():
                        shutil.copyfile(path,directory/path.name)
                        provider_failures.extend({'role':role,**entry} for entry in map(json.loads,path.read_text().splitlines()) if entry.get('kind') in {'failure','local_failure'})
                contexts=env.root/'expert_contexts'
                if contexts.exists():shutil.copytree(contexts,directory/'expert_contexts',dirs_exist_ok=False)
                score=score_run(raw,case['private'])
                failures=[k for k,v in score['checks'].items() if not v]
                result={**score,'success':score['success'] and error is None,'task_id':case['public']['task_id'],
                        'run_id':case['run_id'],'split':plan['split'],'group':case['private']['group'],
                        'error':error,'provider_failures':provider_failures,'failed_checks':failures,'inflight':inflight,'raw_sha256':sha(directory/'raw.json')}
                if raw['state']['lifecycle']!='RUNNING':
                    save_episode_checkpoint(case['run_id'],directory/'checkpoint')
                pilot.write(directory/'result.json',result);results.append(result)
                print(json.dumps({'case':i,'task':result['task_id'],'success':result['success'],'lifecycle':result['lifecycle'],'error':error}),flush=True)
                # Unknown usage or provider/infra failure stops requests. Model
                # failures handled by Runtime are retained and do not stop dev.
                if inflight or error or provider_failures or result['budget'].get('unknown_usage_calls'):break
        finally:rag.close()
    clean=not any(r['inflight'] or r['error'] or r['provider_failures'] or r['budget'].get('unknown_usage_calls') for r in results)
    summary={'status':f"completed_original_{plan['split']}42" if len(results)==42 and clean else 'incomplete_failed_closed',
             'model':plan['model'],'revision':REVISION,'model_kind':plan['model_kind'],'split':plan['split'],
             'evaluation_protocol_sha256':plan['evaluation_protocol_sha256'],'plan_sha256':sha(out/'plan.json'),
             'n':len(results),'expected_n':42,'success_count':sum(x['success'] for x in results),
             'success_rate':sum(x['success'] for x in results)/len(results) if results else None,
             'illegal_proposals':sum(x['illegal_proposals'] for x in results),
             'tokens':sum(x['budget']['tokens'] for x in results),'test_tasks_evaluated':len(results) if plan['split']=='test' else 0,
             'results':results,'base_quality_threshold_applied':False,'formal_sft_activated':False}
    pilot.write(out/'summary.json',summary);return {k:summary[k] for k in ['status','n','success_count','success_rate']}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output');p.add_argument('--budget-report');p.add_argument('--adapter');p.add_argument('--split',choices=['dev','test'],default='dev');p.add_argument('--selection-manifest');p.add_argument('--context-profile');a=p.parse_args()
    if a.mode=='prepare' and not a.budget_report:p.error('--budget-report is required for prepare')
    print(json.dumps(prepare(a.output,a.budget_report,a.adapter,a.split,a.selection_manifest,a.context_profile) if a.mode=='prepare' else execute(a.output)))
