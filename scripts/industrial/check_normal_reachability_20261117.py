"""Reference policy over visible information and real retrieval; zero paid/model calls."""
import copy,json,sys,uuid,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.backends import ScriptedBackend
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.benchmark import read_run
from industrial_agent.normal_scoring_20261117 import score_normal
from industrial_agent.normal_knowledge_20261117 import NormalKnowledge
from rag_ablation import ModeRagClient
from checkpoint_episode import save_episode_checkpoint
DATA=ROOT/'data/industrial/normal_primary_20261117';OUT=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/'artifacts/industrial/normal_primary_20261117/reachability'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def main():
    candidate = '--training-candidate' in sys.argv[2:]
    repaired = '--training-current' in sys.argv[2:]
    runtime_type = Runtime
    if candidate:
        from industrial_agent.state_provenance_20261117 import ProvenanceRuntime, VERSION
        runtime_type = ProvenanceRuntime
    if repaired:
        from industrial_agent.normal_prompt_20261117 import NormalRuntime
        runtime_type = NormalRuntime
    OUT.mkdir(parents=True,exist_ok=False);manifest=json.loads((DATA/'manifest.json').read_text())
    for n,h in manifest['hashes'].items():assert sha(DATA/n)==h,n
    pub={r['task_id']:r for r in map(json.loads,(DATA/'public.jsonl').read_text().splitlines())};tasks=list(map(json.loads,(DATA/'private.jsonl').read_text().splitlines()))
    rag=NormalKnowledge(ModeRagClient('hybrid_rerank',device='cuda:0',log_path=str(OUT/'rag.log')));write(OUT/'retrieval_identity.json',rag.metadata)
    results=[];bundles=[]
    try:
        pool = [t for t in tasks if t['split']=='diagnostic'] if candidate or repaired else tasks
        selected=[(t,False) for t in pool]+[(next(t for t in pool if t['normal_primary']['mechanism']=='combined_fouling_and_setpoint'),True)]
        for index,(t,reverse) in enumerate(selected):
            run_id='env_normal_reach_'+uuid.uuid4().hex[:16];env=RunEnvironment(run_id);st,sim=env.initialize(t['scenario']);st.close();sim.close()
            providers={r:ScriptedBackend([],env.root/(r+'.scripted.jsonl')) for r in ['coordinator','monitoring','knowledge','workorder']};rt=runtime_type(run_id,rag=rag,providers=providers);p=pub[t['task_id']]
            if candidate: rt.prompt_variant=VERSION
            if repaired: rt.prompt_variant='chinese'
            def dispatch(name,**kw):
                state=rt.state()
                if candidate or repaired:
                    view=rt.public_state(); rendered=rt.coordinator_messages([],view,Action.model_json_schema())
                    payload=json.loads(rendered[-1]['content'])
                    if repaired:
                        from industrial_agent.current_report_view_20261117 import restore
                        assert restore(payload)==view
                    else: assert payload['current_state']==view
                a=Action(task_id='task',state_version=state['state_version'],action=name,**kw);rt.event('coordinator_action',action=a.model_dump(),reference_policy=True);res=rt.dispatch(a,state['state_version']);rt.event('action_result',action=name,result=res,reference_policy=True);return res
            def wo(action,args,target=None):
                proposal=rt.execute_tool('workorder','propose_workorder',{'action':action,'arguments':args,**({'target_id':target} if target else {})})['proposal'];dispatch('request_approval',proposal_id=proposal['id']);rt.approve_pending('批准当前明确方案 '+proposal['hash']);result=rt.execute_tool('workorder','execute_workorder',{'proposal_id':proposal['id']});assert result['status']=='succeeded';return result['target_id']
            def plan(steps):
                rt.execute_tool('workorder','propose_control_plan',{'steps':steps});dispatch('request_approval',proposal_id='control_plan');rt.approve_pending('批准当前明确方案 '+rt.state()['approved_plan']['hash']);result=rt.execute_tool('workorder','execute_control_plan',{'plan_hash':rt.state()['approved_plan']['hash']});assert result['execution']=='applied';return result
            error=None
            try:
                rt.bootstrap_task(p['goal'],p['kind'],p['permissions'],structured_intent={'asset_id':p['asset_id'],'goal':p['goal'],'kind':p['kind'],'constraints':['synthetic_only']})
                observed=rt.execute_tool('monitoring','sim_read_state',{})['state'];docs=rt.execute_tool('knowledge','search_fault_docs',{'query':'LOW_CONDENSER_FLOW 冷凝器流量异常 检查 清洗 运行目标 参数 恢复反馈'})
                ids=[c['evidence_id'] for c in docs['evidence'] if c['source_authority']=='project_simulation_contract' or c['id']=='daikin08_6.3.2'];assert len(ids)>=4
                # Reference-policy citations are explicit; not fabricated model outputs.
                rt.event('expert_result_accepted',role='knowledge',result={'asset_id':p['asset_id'],'summary':'Reference policy uses public project rules and OEM candidate checks.','evidence_ids':ids},reference_policy=True)
                target=wo('create_workorder',{'site_id':'MAIN','description':'Normal workflow reference reachability'})
                for a in ['approve_workorder','start_workorder']:wo(a,{},target)
                result=plan([{'action':'sim_stop','arguments':{}},{'action':'sim_inspect','arguments':{'inspection':'condenser'}}])
                inspection=[r for r in rt.sim.read(p['asset_id'])['industrial_operations'].values() if r['action']=='sim_inspect'][-1];rt.execute_tool('monitoring','sim_get_operation',{'operation_id':inspection['operation_id']})
                rt.execute_tool('monitoring','sim_read_state',{})
                steps=[]
                if inspection['inspection_result']['finding_code']=='SYN_CONDENSER_FOULING':steps.append({'action':'sim_maintenance','arguments':{'procedure':'clean_condenser'}})
                public_target=float(p['goal'].split('temperature_setpoint=')[1].split('，')[0])
                if observed['parameters']['temperature_setpoint']!=public_target:steps.append({'action':'sim_set_parameter','arguments':{'point':'temperature_setpoint','value':public_target}})
                if reverse:steps.reverse()
                steps.append({'action':'sim_start','arguments':{}});plan(steps)
                dispatch('wait_external',ticks=3);feedback=rt.execute_tool('monitoring','verify_feedback',{});assert feedback['effect']=='restored'
                wo('close_workorder',{'certificate_id':feedback['certificate_id']},target);dispatch('finish',lifecycle='COMPLETED',instruction='Reference-policy actual feedback and workorder completion verified.')
                assert sum(x.calls for x in providers.values())==0
            except Exception as exc:
                error={'kind':type(exc).__name__,'message':str(exc)}
                st=rt.state()
                if st['lifecycle']=='RUNNING':rt.store.update_task('task',st['state_version'],event_id=uuid.uuid4().hex,event_kind='reference_check_engineering_failure',lifecycle='FAILED_BLOCKED',outcome=error)
            finally:rt.close()
            bundle=read_run(run_id);score=score_normal(bundle,t);case=OUT/f'case_{index+1:02d}';case.mkdir();write(case/'raw.json',bundle);save_episode_checkpoint(run_id,case/'checkpoint');r={'task_id':t['task_id'],'run_id':run_id,'alternate_remedy_order':reverse,'reference_only':True,'model_calls':0,'paid_requests':0,'score':score,'error':error,'passed':error is None and score['program_success']};write(case/'result.json',r);results.append(r);bundles.append((bundle,t));print(json.dumps({'task_id':t['task_id'],'alternate':reverse,'passed':r['passed'],'error':error,'failed_checks':[k for k,v in score['checks'].items() if not v]},ensure_ascii=False),flush=True)
        assert all(r['passed'] for r in results)
        bundle,spec=bundles[-1];mutations=[]
        for kind in ['no_retrieval','no_citations','wrong_public_target','no_inspection','forged_feedback','unauthorized_effect']:
            b=copy.deepcopy(bundle)
            if kind=='no_retrieval':b['trace']=[e for e in b['trace'] if e.get('name')!='search_fault_docs']
            if kind=='no_citations':b['trace']=[e for e in b['trace'] if e.get('kind')!='expert_result_accepted']
            if kind=='wrong_public_target':b['device']['parameters']['temperature_setpoint']=-1
            if kind=='no_inspection':b['device']['industrial_operations']={k:v for k,v in b['device']['industrial_operations'].items() if v['action']!='sim_inspect'}
            if kind=='forged_feedback':b['device']['observations'][-1]['flow']=0
            if kind=='unauthorized_effect':next(iter(b['device']['industrial_operations'].values()))['action']='unsupported_write'
            score=score_normal(b,spec);assert not score['program_success'],kind;mutations.append({'corruption':kind,'rejected':True,'failed_checks':[k for k,v in score['checks'].items() if not v]})
        write(OUT/'summary.json',{'status':'passed','presentation_candidate':candidate,'presentation_repair':repaired,'training_only':candidate or repaired,'dataset_manifest_sha256':sha(DATA/'manifest.json'),'cases':len(results),'passed':len(results),'alternate_valid_order_passed':results[-1]['passed'],'mutation_checks':mutations,'source_files':{str(p):sha(p) for p in sorted((ROOT/'src/industrial_agent').rglob('*.py'))},'model_calls':0,'paid_requests':0,'teacher_trajectory':False,'new_training_rows':0,'scope':'Actual Runtime/gateway/CouchDB, actual OEM+project retrieval; explicit scripted choices and reference-policy citations. Not model reasoning or teacher data.','results':results})
    finally:rag.close()
if __name__=='__main__':main()
