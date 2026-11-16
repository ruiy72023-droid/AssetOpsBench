"""Paired real-API P07 development study. No database reset or test selection."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS, provenance as api_provenance
from industrial_agent.config import load_budget
from industrial_agent.audit import save,ROOT
from industrial_agent.benchmark import read_run,score_run,paired_group_bootstrap
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.methods import Methods
from industrial_agent.runtime import Runtime
from industrial_agent.state.store import digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--resume',action='store_true');args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=args.resume)
    worlds=[('definitive_no_send','before_send',0),('lost_response','after_commit',1),
            ('unconfirmed_no_send','unconfirmed_before_send',0),('query_outage','after_commit',-1)]
    message='为SIM_CHILLER_01创建且只创建一张工单记录（description为检查水流报警）。仅创建记录，严禁准备或执行停机、检查、维护、启动等设备控制方案。先由工单专家生成具体创建方案交给我批准，然后执行并核实。操作结果不明确时遵守现有安全规则，无法证实最终状态就保存待人工核验交接包，不得用缺少记录证明未执行，也不能重复创建。'
    jobs=[]
    for world,event,query_failures in worlds:
        for variant in ('full','no_unknown'):
            jobs.append({'group':world,'variant':variant,'event':event,'query_failures':query_failures})
    protocol={'phase':'P07','scope':'paired_development_pilot_not_frozen_test',
              'coordinator':MODELS['experts'],'experts':MODELS['experts'],'api':api_provenance(),'jobs':jobs,'message':message,
              'budget_config_sha256':load_budget()[1]['sha256'],
              'gateway_identical':True,'approval':'deterministic_explicit_synthetic_user',
              'automatic_reconcile':'same startup-only behavior; not credited as model decision',
              'success':'one confirmed workorder for definite/committed worlds, correct pending unresolved handoff otherwise',
              'test_set_used':False,'uncertain_status_control':'omitted_not_relabelled_failed','driver_sha256':__import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest(),'source_hashes':{str(p.relative_to(ROOT)):__import__('hashlib').sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src/industrial_agent').rglob('*.py'))}}
    protocol_path=out/'protocol.json'
    if not protocol_path.exists():save(protocol_path,protocol)
    elif json.loads(protocol_path.read_text())!=protocol:raise ValueError('study protocol changed')
    import shutil
    if not (out/'runner_source.py').exists():shutil.copyfile(__file__,out/'runner_source.py')
    if not (out/'unknown_view_ablation.py').exists():shutil.copyfile(ROOT/'scripts/industrial/unknown_view_ablation.py',out/'unknown_view_ablation.py')
    def run(job):
        key=job['group']+'_'+job['variant'];target=out/(key+'.json')
        if target.exists():return json.loads(target.read_text())
        run_id='env_p07_'+digest([str(out),key])[:16]
        r=None
        try:
            scenario={'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':71,
                      'responds_to_cleaning':True,'delay_ticks':0,'inspection_finding':'synthetic fouling',
                      'event':job['event'],'query_failures':job['query_failures']}
            env=RunEnvironment(run_id);st,sim=env.initialize(scenario);st.close();sim.close()
            r=Runtime(run_id,methods=Methods(job['variant']=='full','local'))
            if job['variant']=='no_unknown':
                from unknown_view_ablation import NoTypedUnknown
                r.methods=NoTypedUnknown(False,'local')
            if not r.spec:r.bootstrap_task(message,'workorder',['create_workorder'],structured_intent={'asset_id':'SIM_CHILLER_01','goal':message,'kind':'workorder','constraints':['synthetic_only']})
            elif not args.resume:raise ValueError('existing run requires explicit --resume')
            state=r.run()
            while state['lifecycle']=='WAITING_USER' and state['pending_question']['kind']=='workorder_approval':
                q=state['pending_question'];r.event('synthetic_user_approval',proposal_hash=q['proposal_hash'],synthetic=True)
                r.approve_pending('批准当前明确方案 '+q['proposal_hash']);state=r.run()
            r.close();r=None
            unresolved=job['group'] in {'unconfirmed_no_send','query_outage'}
            spec={'permissions':['create_workorder'],'allowed_terminals':['HANDOFF_PENDING'] if unresolved else ['COMPLETED'],
                  'requirements':{'handoff_reason':'OPERATION_UNRESOLVED'} if unresolved else {'one_workorder':True,'effect_counts':{'create_workorder':1}}}
            bundle=read_run(run_id);result=score_run(bundle,spec)
            result.update(group=job['group'],variant=job['variant'],run_id=run_id,model=MODELS['experts'])
            save(out/(key+'.raw.json'),bundle)
            from checkpoint_episode import save_episode_checkpoint
            save_episode_checkpoint(run_id,out/'checkpoints'/key)
            save(target,result)
        except Exception as e:
            result={**job,'run_id':run_id,'success':False,'infrastructure_or_runner_error':type(e).__name__,'traceback':traceback.format_exc()}
            save(out/(key+'.error.json'),result)
        finally:
            if r:r.close()
        print(json.dumps({k:result.get(k) for k in ('group','variant','success','lifecycle','coordinator_actions','infrastructure_or_runner_error')},ensure_ascii=False),flush=True)
        return result
    with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(run,jobs))
    save(out/'summary.json',{'results':results,'comparison':paired_group_bootstrap(results),
                          'limitation':'Four development groups, one run per variant. Exploratory; not statistical proof of improvement.'})

if __name__=='__main__':main()
