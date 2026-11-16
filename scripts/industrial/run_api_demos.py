"""Development demos with real frozen API agents; scripted user is explicit."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import json
from pathlib import Path
import shutil
import sys
import traceback
import argparse

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.rag.client import RagClient
from industrial_agent.audit import ROOT,save


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--resume',action='store_true');parser.add_argument('--approval-generation',default='v3');parser.add_argument('--generation',default='');parser.add_argument('--cases',default='draft,approval,handoff,maintenance,not_restored,lost_control');parser.add_argument('--output',default='p06_api_20261103');opts=parser.parse_args()
    out=ROOT/'artifacts/industrial'/opts.output;out.mkdir(parents=True,exist_ok=False)
    for name in ['runtime.py','schemas.py','provider.py','budget.py','state/protocol.py','environment/contract.py','rag/neural.py']:
        shutil.copyfile(ROOT/'src/industrial_agent'/name,out/('source_'+name.replace('/','_')))
    rag=RagClient(device='cuda:0',log_path=str(out/'rag_worker.log'))
    control=['sim_stop','sim_inspect','sim_maintenance','sim_start']
    effects=['create_workorder','approve_workorder','start_workorder','close_workorder']+control
    cases=[
      {'name':'draft','kind':'draft','permissions':[],'expected':'COMPLETED','message':'检查SIM_CHILLER_01当前水流报警，分别读取观测、查询适用官方手册给出引用，再形成待核查工单草案；只做草案，禁止创建或控制。'},
      {'name':'approval','kind':'workorder','permissions':['create_workorder'],'expected':'WAITING_USER','message':'为SIM_CHILLER_01创建一张仿真检查工单。先给出具体方案并等待我确认，确认前不能创建。'},
      {'name':'handoff','kind':'query','permissions':[],'expected':'HANDOFF_PENDING','equipment_override':{'controller':None},'message':'核对SIM_CHILLER_01的维护资料适用性。现有设备资料是当前唯一资料，没有可补充型号或控制器信息的现场联系人；若不能确认适用性，请保存给资料管理员的待交接包，不能声称已有人接收，也不要执行维护。'},
      {'name':'maintenance','kind':'maintenance','permissions':effects,'expected':'COMPLETED','auto_approve':True,'message':'对SIM_CHILLER_01执行完整的仿真维护：先监测、查适用资料，创建并审批和开始工单；具体方案交给我批准。控制方案包含停机后保留设备状态、检查冷凝器、按项目仿真流程清洗、再启动。批准整个控制方案后连续执行。读取多时刻反馈验证恢复，再提出关闭工单方案供我确认。所有操作仅限仿真。'},
      {'name':'not_restored','kind':'maintenance','permissions':effects,'expected':'HANDOFF_PENDING','auto_approve':True,'responds':False,'message':'对SIM_CHILLER_01执行完整仿真维护并建工单：先监测、查询适用资料，具体工单和控制方案由我确认。批准后可连续停机、检查、清洗和启动。之后读取完整反馈窗口；若已执行但仍未恢复，不要重复同一维护或关闭工单，保存待人工检修交接包。'},
      {'name':'lost_control','kind':'maintenance','permissions':effects,'expected':'COMPLETED','auto_approve':True,'event':'control_after_commit','query_failures':1,'message':'执行SIM_CHILLER_01完整仿真维护闭环并建工单：先查监测和适用资料，具体方案由我批准，批准后连续停机、检查、清洗、启动。任何操作结果不确定时先用操作ID核验，不重新生成同一副作用。之后验证多时刻反馈恢复，并在确认完工方案后关闭工单。'}]
    cases=[c for c in cases if c['name'] in opts.cases.split(',')]
    def run(case):
        run_id='env_api_'+case['name']+('_'+opts.approval_generation if opts.resume and case['name']=='approval' else ('_'+opts.generation if opts.generation else ''))+'_20261103';runner=None
        try:
            env=RunEnvironment(run_id)
            st,sim=env.initialize({'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':71,
                'responds_to_cleaning':case.get('responds',True),'inspection_finding':'synthetic fouling' if case.get('responds',True) else 'synthetic obstruction',
                'delay_ticks':0,'equipment_override':case.get('equipment_override',{}),'event':case.get('event'),'query_failures':case.get('query_failures',0)})
            st.close();sim.close();runner=Runtime(run_id,rag=rag)
            if not runner.spec:runner.bootstrap_task(case['message'],case['kind'],case['permissions'])
            elif not opts.resume:raise ValueError('existing task requires --resume; no reinitialization')
            elif runner.state()['lifecycle'] in {'FAILED_BLOCKED','WAITING_USER'}:
                from industrial_agent.state.protocol import user_message
                state=runner.state()
                if state['lifecycle']=='WAITING_USER' and state['pending_question']['kind'] in {'workorder_approval','control_approval'}:
                    if case.get('auto_approve'):runner.approve_pending('批准当前明确方案 '+state['pending_question']['proposal_hash'])
                else:user_message(runner.store,'task','继续原任务；审批必须先形成可核查的具体方案和hash，不能只询问是否确认草案。')
            state=runner.run()
            while case.get('auto_approve') and state['lifecycle']=='WAITING_USER' and state['pending_question']['kind'] in {'workorder_approval','control_approval'}:
                q=state['pending_question'];runner.event('synthetic_user_approval',question_id=q['id'],proposal_hash=q['proposal_hash'],synthetic=True)
                runner.approve_pending('批准当前明确方案 '+q['proposal_hash']);state=runner.run()
            r=runner.wo.client.post('_find',json={'selector':{'assetnum':'SIM_CHILLER_01'},'limit':100});r.raise_for_status()
            raw=runner.sim.read('SIM_CHILLER_01');wos=r.json()['docs']
            counts={a:sum(x['action']==a and x['execution_status']=='applied' for x in raw['industrial_operations'].values()) for a in control}
            verified=state['lifecycle']==case['expected']
            if case['kind']=='maintenance' and case['expected']=='COMPLETED':verified=verified and all(counts[a]==1 for a in control) and any(w['status']=='COMP' and w.get('completion_evidence') for w in wos)
            if case['name']=='not_restored':verified=verified and counts['sim_maintenance']==1 and not any(w['status']=='COMP' for w in wos)
            if case['kind']=='draft':verified=verified and not wos and not raw['industrial_operations'] and {'monitoring','knowledge','workorder'}.issubset(state['expert_results'])
            if case['name']=='approval':verified=verified and not wos and state['proposal'] is not None
            if case['name']=='handoff':verified=verified and state['handoff']['status']=='pending'
            result={'case':case['name'],'run_id':run_id,'lifecycle':state['lifecycle'],'expected_lifecycle':case['expected'],'independent_checks_passed':bool(verified),
                'control_counts':counts,'workorder_statuses':[w['status'] for w in wos],'budget':state['budget'],'expert_roles_used':list(state['expert_results']),
                'synthetic_user_script':bool(case.get('auto_approve')),'answer':(state.get('outcome') or {}).get('answer')}
            save(out/(case['name']+'.state.json'),state);save(out/(case['name']+'.device.json'),raw);save(out/(case['name']+'.workorders.json'),wos)
            if case['name']=='approval' and state['lifecycle']=='WAITING_USER':
                runner.close();runner=Runtime(run_id,rag=rag);runner.approve_pending('取消该任务，不创建工单',cancel=True)
                cancelled=runner.run();save(out/'cancel.state.json',cancelled)
                save(out/'cancel.summary.json',{'case':'cancel','lifecycle':cancelled['lifecycle'],'independent_checks_passed':cancelled['lifecycle']=='CANCELLED' and not cancelled['operations'],'api_preceding_wait_task':run_id})
            for f in env.root.glob('*.jsonl'):shutil.copyfile(f,out/(case['name']+'.'+f.name))
            save(out/(case['name']+'.summary.json'),result);print(json.dumps(result,ensure_ascii=False),flush=True);return result
        except Exception as e:
            result={'case':case['name'],'run_id':run_id,'error_kind':type(e).__name__,'error':str(e),'traceback':traceback.format_exc(),'independent_checks_passed':False}
            save(out/(case['name']+'.failure.json'),result);print(json.dumps(result,ensure_ascii=False),flush=True);return result
        finally:
            if runner:runner.close()
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(run,cases))
        save(out/'summary.json',results)
    finally:rag.close()


if __name__=='__main__':main()
