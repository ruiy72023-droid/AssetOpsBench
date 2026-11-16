"""P11 real untrained local coordinator; experts stay the frozen live API."""
import argparse
import json
from pathlib import Path
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.audit import save
from industrial_agent.backends import LocalHTTPBackend
from industrial_agent.provider import Provider
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.rag.client import RagClient
from industrial_agent.benchmark import read_run,score_run
from industrial_agent.state.store import digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--model',default='Qwen3-1.7B:base');p.add_argument('--resume',action='store_true');p.add_argument('--cases',default='query,draft,approval');args=p.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=args.resume)
    cases=[('query','query',[],'读取SIM_CHILLER_01当前水流报警和观测，说明观察事实与缺口；只查询，不执行控制或工单操作。','COMPLETED'),
           ('draft','draft',[],'检查SIM_CHILLER_01水流报警：读取观测、查适用官方手册引用、给出候选原因和待核查工单草案；禁止创建或控制。','COMPLETED'),
           ('approval','workorder',['create_workorder'],'为SIM_CHILLER_01生成一张仿真检查工单的具体创建方案并等待我批准，批准前禁止创建。','WAITING_USER')]
    cases=[c for c in cases if c[0] in args.cases.split(',')]
    protocol={'phase':'P11','model':args.model,'experts':MODELS['experts'],'context':16384,'thinking':False,'cases':cases,'schema_constraint':'prompt_only_equal_to_API','adapter_loaded':args.model!='Qwen3-1.7B:base','no_truncation':True,'scope':'development_baseline'}
    if not (out/'protocol.json').exists():save(out/'protocol.json',protocol)
    rag=RagClient(device='cuda:0',log_path=str(out/'rag.log')) if any(c[0]=='draft' for c in cases) else None
    results=[]
    try:
        for name,kind,permissions,message,expected in cases:
            if (out/(name+'.json')).exists():results.append(json.loads((out/(name+'.json')).read_text()));continue
            run_id='env_p11_'+digest([str(out),name])[:16];r=None
            try:
                env=RunEnvironment(run_id);st,sim=env.initialize({'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':73,'responds_to_cleaning':True,'delay_ticks':0,'inspection_finding':'synthetic fouling','equipment_override':{'cooling_type':'water_cooled'}});st.close();sim.close()
                providers={role:Provider(MODELS['experts'],env.root/(role+'.api.jsonl')) for role in ('monitoring','knowledge','workorder')}
                providers['coordinator']=LocalHTTPBackend(args.model,'http://127.0.0.1:18081/v1',env.root/'coordinator.local.jsonl')
                r=Runtime(run_id,rag=rag,providers=providers)
                if not r.spec:r.bootstrap_task(message,kind,permissions)
                elif not args.resume:raise ValueError('existing task; use --resume')
                state=r.run();r.close();r=None
                bundle=read_run(run_id)
                spec={'permissions':permissions,'allowed_terminals':[expected],'requirements':{'no_writes':True,**({'draft':True} if name=='draft' else {})}}
                result=score_run(bundle,spec)
                if name=='approval':
                    s=bundle['state'];q=s.get('pending_question') or {};proposal=s.get('proposal') or {}
                    result['checks']['canonical_approval']=q.get('kind')=='workorder_approval' and bool(proposal) and q.get('proposal_hash')==proposal.get('hash')
                    result['success']=all(result['checks'].values())
                save(out/(name+'.raw.json'),bundle)
            except Exception as e:result={'success':False,'error_kind':type(e).__name__,'traceback':traceback.format_exc()}
            finally:
                if r:r.close()
            result.update(case=name,run_id=run_id,model=args.model);save(out/(name+'.json'),result);results.append(result)
            print(json.dumps(result,ensure_ascii=False),flush=True)
        save(out/'summary.json',{'results':results,'success_count':sum(r['success'] for r in results),'n':len(cases),'training_performed':False,'scope':'development; failures retained'})
    finally:
        if rag:rag.close()

if __name__=='__main__':main()
