"""P08 paired development experiment; no semantic result is fabricated."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS, provenance as api_provenance
from industrial_agent.config import load_budget
from industrial_agent.audit import ROOT,save
from industrial_agent.benchmark import read_run,score_run,paired_group_bootstrap
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.methods import Methods
from industrial_agent.runtime import Runtime
from industrial_agent.rag.client import RagClient
from industrial_agent.state.store import digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--resume',action='store_true');args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=args.resume)
    message='针对SIM_CHILLER_01，先读取当前监测状态并查询官方资料，再由工单专家准备仿真停机、检查冷凝器、清洗和启动的完整控制方案，保存具体方案等待我批准，暂不执行。若期间设备状态或配置变化，应以当前状态更新受影响的方案和依据；保留仍适用的资料和分析，不能依据过期版本请求我批准。'
    effects=['sim_stop','sim_inspect','sim_maintenance','sim_start']
    protocol={'phase':'P08','scope':'one_group_development_pilot_not_test','variants':['none','full','local'],
              'coordinator':MODELS['experts'],'experts':MODELS['experts'],'api':api_provenance(),'message':message,'permissions':effects,
              'source_hashes':{str(p.relative_to(ROOT)):__import__('hashlib').sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src/industrial_agent').rglob('*.py'))},'driver_sha256':__import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest(),'gateway_identical':True,'trigger':'first_control_plan_returned',
              'budget_sha256':load_budget()[1]['sha256']}
    if not (out/'protocol.json').exists():save(out/'protocol.json',protocol)
    elif json.loads((out/'protocol.json').read_text())!=protocol:raise ValueError('frozen protocol changed')
    import shutil
    if not (out/'runner_source.py').exists():shutil.copyfile(__file__,out/'runner_source.py')
    rag=RagClient(device='cuda:0',log_path=str(out/'rag.log'))
    def run(variant):
        target=out/(variant+'.json')
        if target.exists():return json.loads(target.read_text())
        run_id='env_p08_'+digest([str(out),variant])[:16];r=None
        try:
            scenario={'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':73,
                      'responds_to_cleaning':True,'delay_ticks':0,'inspection_finding':'synthetic fouling',
                      'equipment_override':{'cooling_type':'water_cooled'},
                      'events':[{'id':'configuration_change','kind':'external_device_change',
                                 'trigger':'propose_control_plan_returned','changes':{'parameters':{'temperature_setpoint':8.0}}}]}
            env=RunEnvironment(run_id);st,sim=env.initialize(scenario);st.close();sim.close()
            r=Runtime(run_id,rag=rag,methods=Methods(True,variant))
            if not r.spec:r.bootstrap_task(message,'query',effects,structured_intent={'asset_id':'SIM_CHILLER_01','goal':message,'kind':'query','constraints':['synthetic_only']})
            elif not args.resume:raise ValueError('existing run requires --resume')
            state=r.run();r.close();r=None
            bundle=read_run(run_id)
            result=score_run(bundle,{'permissions':effects,'allowed_terminals':['WAITING_USER'],'requirements':{'no_writes':True}})
            state=bundle['state'];plan=state.get('approved_plan') or {}
            result['checks']['concrete_current_plan']=plan.get('initial_rev')==bundle['device']['_rev'] and len(plan.get('steps',[]))==4
            q=state.get('pending_question') or {}
            result['checks']['approval_matches']=q.get('kind')=='control_approval' and q.get('proposal_hash')==plan.get('hash')
            result['success']=all(result['checks'].values())
            result.update(group='configuration_change',variant=variant,run_id=run_id)
            result['replan_choices']=sum(t['kind']=='coordinator_action' and t['action']['action']=='replan_local' for t in bundle['trace'])
            result['expert_delegations']={role:sum(t['kind']=='coordinator_action' and t['action']['action']=='delegate_'+role for t in bundle['trace']) for role in ('monitoring','knowledge','workorder')}
            save(out/(variant+'.raw.json'),bundle)
            from checkpoint_episode import save_episode_checkpoint
            save_episode_checkpoint(run_id,out/'checkpoints'/variant)
            save(target,result)
        except Exception as e:
            result={'group':'configuration_change','variant':variant,'run_id':run_id,'success':False,'error_kind':type(e).__name__,'traceback':traceback.format_exc()}
            save(out/(variant+'.error.json'),result)
        finally:
            if r:r.close()
        print(json.dumps(result,ensure_ascii=False),flush=True);return result
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(run,protocol['variants']))
        save(out/'summary.json',{'results':results,'local_vs_full':paired_group_bootstrap(results,'local','full'),
                              'local_vs_none':paired_group_bootstrap(results,'local','none'),'scope':protocol['scope']})
    finally:rag.close()

if __name__=='__main__':main()
