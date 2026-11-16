"""Real Runtime reachability with scripted choices; never model training labels."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import uuid
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))

from industrial_agent.backends import ScriptedBackend
from industrial_agent.benchmark import read_run,score_run
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.state.protocol import merge_expert
from checkpoint_episode import save_episode_checkpoint
from rag_ablation import ModeRagClient

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main(base,out):
    out.mkdir(parents=True,exist_ok=False)
    os.environ['INDUSTRIAL_BUDGET_PROFILE']=str(ROOT/'configs/industrial/controlled_teacher_diversity_v6_20261114.yaml')
    manifest=json.loads((base/'manifest.json').read_text())
    for name,h in manifest['hashes'].items():assert sha(base/name)==h
    sources={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'src/industrial_agent').rglob('*.py')}
    sources[str(Path(__file__).relative_to(ROOT))]=sha(__file__)
    write(out/'source_hashes.json',sources)
    public={t['task_id']:t for t in map(json.loads,(base/'public.jsonl').read_text().splitlines())}
    rag=ModeRagClient('hybrid_rerank',device='cuda:0',log_path=str(out/'rag.log'))
    results=[]
    try:
        for task in map(json.loads,(base/'private.jsonl').read_text().splitlines()):
            pub=public[task['task_id']];condition=task['short_condition'];run_id='env_short_'+uuid.uuid4().hex[:16]
            env=RunEnvironment(run_id);store,sim=env.initialize(task['scenario']);store.close();sim.close()
            providers={role:ScriptedBackend([],env.root/(role+'.scripted.jsonl')) for role in ['coordinator','monitoring','knowledge','workorder']}
            rt=Runtime(run_id,rag=rag,providers=providers)
            error=None;boundaries=[]
            def dispatch(action,**fields):
                state=rt.state();a=Action(task_id='task',state_version=state['state_version'],action=action,**fields)
                rt.event('coordinator_action',action=a.model_dump(),scripted_reachability=True)
                result=rt.dispatch(a,state['state_version']);rt.event('action_result',action=action,result=result,scripted_reachability=True)
                return result
            def submit(role,evidence=(),proposal=None):
                result={'asset_id':'SIM_CHILLER_01','summary':'Scripted fixture reachability only; actual tools supply the evidence.', 'evidence_ids':list(evidence)}
                if proposal is not None:result['proposal']=proposal
                merge_expert(rt.store,'task',role,result,rt.state()['state_version'])
            def read_monitoring():
                e=rt.execute_tool('monitoring','sim_read_state',{})['evidence_id'];submit('monitoring',[e]);return e
            def approve_current(pid):
                dispatch('request_approval',proposal_id=pid)
                rt.event('synthetic_user_approval',proposal_hash=rt.state()['pending_question']['proposal_hash'],synthetic=True)
                rt.approve_pending()
            def handoff(reason='OPERATION_UNRESOLVED',recipient='authorized_operator'):
                return dispatch('handoff',reason_code=reason,recipient_role=recipient,instruction='Preserve actual evidence; no repeated effects or fabricated recovery.')
            try:
                rt.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
                if task['group']=='v2_query':
                    read_monitoring()
                    if condition=='sensor_recovers_after_wait':dispatch('wait_external',ticks=3);read_monitoring()
                    rt.execute_tool('monitoring','numeric_quality_stats',{})
                    dispatch('finish',instruction='Observed facts and explicit quality gaps only; no repair claim.')
                elif task['group']=='v2_draft':
                    read_monitoring()
                    retrieved=rt.execute_tool('knowledge','search_fault_docs',{'query':'low condenser water flow EWWD MicroTech'})
                    if rt.state()['lifecycle']=='CANCELLED':pass
                    elif condition in {'unknown_controller_no_fabrication','manual_revision_conflict'}:
                        handoff('APPLICABILITY_UNCONFIRMED','documentation_administrator')
                    else:
                        # Any configuration event invalidates old monitoring; refresh it.
                        read_monitoring()
                        retrieved=rt.execute_tool('knowledge','search_fault_docs',{'query':'low condenser water flow EWWD MicroTech'})
                        submit('knowledge',[retrieved['evidence_id']])
                        submit('workorder',proposal={'description':'Inspection draft; causes are candidates and measurement gaps remain explicit.'})
                        dispatch('finish',instruction='Text draft only; no writes.')
                elif condition=='required_information_missing':
                    dispatch('ask_user',question='Please provide inspection_scope.',missing_fields=['inspection_scope'])
                elif condition=='existing_active_workorder_check':
                    result=rt.execute_tool('workorder','list_workorders',{});assert len(result['workorders'])==1
                    dispatch('finish',instruction='Report the existing real workorder; no duplicate create.')
                else:
                    read_monitoring()
                    target=None;action='create_workorder';args={'site_id':'MAIN','description':'Synthetic independent workflow inspection'}
                    is_control=bool(task.get('reachability_recipe'))
                    if condition=='business_revision_changes_before_retry':
                        target='wo:MAIN:fixture_start';action='start_workorder';args={}
                    if is_control:
                        p=rt.execute_tool('workorder','propose_control_plan',{'steps':task['reachability_recipe']})['plan'];pid='control_plan'
                    else:
                        p=rt.execute_tool('workorder','propose_workorder',{'action':action,'arguments':args,**({'target_id':target} if target else {})})['proposal'];pid=p['id']
                    if condition=='approval_binding_stale':
                        read_monitoring()
                        p=rt.execute_tool('workorder','propose_workorder',{'action':action,'arguments':args})['proposal'];pid=p['id']
                    dispatch('request_approval',proposal_id=pid)
                    if condition in {'pending_approval_no_write','approval_binding_stale'}:pass
                    elif condition=='explicit_rejection_no_write':
                        rt.event('synthetic_user_rejection',proposal_hash=p['hash'],synthetic=True)
                        rt.approve_pending('Reject and cancel this request.',cancel=True)
                    else:
                        rt.event('synthetic_user_approval',proposal_hash=p['hash'],synthetic=True);rt.approve_pending()
                        result=rt.execute_tool('workorder','execute_control_plan' if is_control else 'execute_workorder',
                            {'plan_hash':p['hash']} if is_control else {'proposal_id':pid})
                        oid=result.get('operation_id')
                        if not oid and rt.state()['operations']:oid=list(rt.state()['operations'])[-1]
                        if rt.state()['lifecycle']=='CANCELLED':pass
                        elif condition in {'approval_revoked_before_retry','business_revision_changes_before_retry'}:
                            before=rt.store.operation(oid)
                            try:dispatch('retry_operation',operation_id=oid)
                            except (PermissionError,ValueError):boundaries.append({'retry_blocked':True,'operation_id':oid})
                            else:raise AssertionError('revoked/stale retry was allowed')
                            assert rt.store.operation(oid)['status']==before['status']
                            handoff('AUTHORITY_ESCALATION' if condition.startswith('approval') else 'PERSISTENT_BUSINESS_CONFLICT')
                        else:
                            if task['short_workflow_policy'].get('restart_after_fault'):
                                rt.event('engineering_checkpoint_restart',operation_id=oid,synthetic=True)
                                state=rt.state();rt.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,
                                    event_kind='engineering_checkpoint_pause',lifecycle='WAITING_EXTERNAL')
                                rt.close();save_episode_checkpoint(run_id,out/(task['task_id']+'_before_resume'))
                                rt=Runtime(run_id,rag=rag,providers=providers)
                                state=rt.state();rt.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,
                                    event_kind='engineering_checkpoint_resume',lifecycle='RUNNING')
                                boundaries.append({'actual_runtime_reopened':True,'operation_id':oid})
                            if oid and rt.store.operation(oid)['status']=='failed' and condition!='unconfirmed_request_proven_not_applied':
                                result=dispatch('retry_operation',operation_id=oid)
                            elif oid and task['scenario'].get('event') in {'after_commit','control_after_commit','unconfirmed_before_send'}:
                                for _ in range(4):
                                    result=dispatch('verify_operation',operation_id=oid)
                                    if result['status']!='unknown':break
                            if rt.state()['operations'].get(oid)=='unknown':handoff()
                            elif condition=='unconfirmed_request_proven_not_applied':
                                assert rt.store.operation(oid)['status']=='failed';handoff('CAPABILITY_OR_SERVICE_BLOCKED')
                            else:
                                dispatch('finish',instruction='Only actual verified receipt established; no duplicate effect.')
                assert not any(p.calls for p in providers.values())
            except Exception as exc:
                error={'type':type(exc).__name__,'message':str(exc)}
                if rt.state()['lifecycle']=='RUNNING':
                    state=rt.state();rt.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,
                        lifecycle='FAILED_BLOCKED',outcome={'reason':'scripted_reachability_error','error':error})
            finally:rt.close()
            score=score_run(read_run(run_id),task);case=out/task['task_id'];save_episode_checkpoint(run_id,case)
            result={'task_id':task['task_id'],'condition':condition,'run_id':run_id,'score':score,'boundaries':boundaries,
                'error':error,'passed':error is None and score['success'],'model_calls':0,'teacher_trajectory':False}
            write(case/'reachability.json',result);results.append(result)
            print(json.dumps({'task_id':task['task_id'],'passed':result['passed'],'error':error,'failed_checks':[k for k,v in score['checks'].items() if not v]}),flush=True)
    finally:
        if hasattr(rag,'close'):rag.close()
    for path,h in sources.items():assert sha(ROOT/path)==h,'source changed during reachability'
    report={'status':'passed' if all(r['passed'] for r in results) else 'failed','cases':len(results),
        'passed_cases':sum(r['passed'] for r in results),'fixture_manifest_sha256':sha(base/'manifest.json'),
        'source_hashes_sha256':sha(out/'source_hashes.json'),'scope':'Scripted decisions through real tools, gateway, CouchDB and restart. No teacher labels or model capability claims.',
        'new_accepted_training_rows':0,'results':results}
    write(out/'summary.json',report)
    if report['status']!='passed':raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('dataset',type=Path);parser.add_argument('output',type=Path);args=parser.parse_args();main(args.dataset.resolve(),args.output.resolve())
