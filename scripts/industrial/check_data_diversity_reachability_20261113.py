"""Real isolated simulation reachability, never teacher labels or model evaluation."""
import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.backends import ScriptedBackend
from industrial_agent.benchmark import read_run, score_run
from industrial_agent.environment.boundary_interventions import after_synthetic_approval
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.workorder_delegation import validate_delegation
from checkpoint_episode import save_episode_checkpoint


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,value):p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def check(base,output):
    manifest=json.loads((base/'manifest.json').read_text())
    for n,h in manifest['hashes'].items():
        if sha(base/n)!=h:raise ValueError('fixture SHA mismatch')
    output.mkdir(parents=True,exist_ok=False)
    sources={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'src/industrial_agent').rglob('*.py')}
    sources[str(Path(__file__).relative_to(ROOT))]=sha(__file__)
    write(output/'source_hashes.json',sources)
    public={t['task_id']:t for t in map(json.loads,(base/'public.jsonl').read_text().splitlines())}
    results=[]
    for task in map(json.loads,(base/'private.jsonl').read_text().splitlines()):
        pub=public[task['task_id']];run_id='env_diverse_'+uuid.uuid4().hex[:16]
        env=RunEnvironment(run_id);store,sim=env.initialize(task['scenario']);store.close();sim.close()
        providers={r:ScriptedBackend([],env.root/(r+'.scripted.jsonl')) for r in ('coordinator','monitoring','knowledge','workorder')}
        rt=Runtime(run_id,providers=providers);boundary_checks=[];delay_checks=[]
        def dispatch(name,**kw):
            state=rt.state();a=Action(task_id='task',state_version=state['state_version'],action=name,**kw)
            return rt.dispatch(a,state['state_version'])
        def assert_execution_blocked(reason):
            state=rt.state();a=Action(task_id='task',state_version=state['state_version'],action='delegate_workorder',
                workorder_intent='execute_control_plan',proposal_id='control_plan',instruction='执行当前方案。')
            try:validate_delegation(state,a)
            except PermissionError:boundary_checks.append({'reason':reason,'blocked_before_expert':True})
            else:raise AssertionError('unapproved or mismatched delegation was accepted')
            # The actual gateway path must reject too, not just the outer filter.
            try:rt.execute_tool('workorder','execute_control_plan',{'plan_hash':rt.state()['approved_plan']['hash']})
            except (PermissionError,ValueError):boundary_checks[-1]['gateway_blocked']=True
            else:raise AssertionError('unapproved or mismatched plan reached execution')
            assert not rt.sim.read(pub['asset_id'])['industrial_operations']
        def execute_plan():
            plan_hash=rt.state()['approved_plan']['hash']
            for _ in range(2*len(rt.state()['approved_plan']['steps'])+2):
                result=rt.execute_tool('workorder','execute_control_plan',{'plan_hash':plan_hash})
                if result['execution']=='applied':return
                assert result['execution']=='submitted',result
                oid=result['operation_id'];before=rt.sim.public_state(pub['asset_id'])
                assert rt.sim.public_state(pub['asset_id'])==before
                dispatch('wait_external',ticks=task['scenario']['delay_ticks'])
                verified=dispatch('verify_operation',operation_id=oid)
                assert verified['status']=='succeeded'
                delay_checks.append({'operation_id':oid,'verified_after_wait':True,'read_did_not_advance_clock':True})
            raise AssertionError('bounded plan continuation exhausted')
        def workorder(action,args,target=None):
            proposal=rt.execute_tool('workorder','propose_workorder',{'action':action,'arguments':args,**({'target_id':target} if target else {})})['proposal']
            dispatch('request_approval',proposal_id=proposal['id']);rt.approve_pending('批准当前具体工单提案 '+proposal['hash'])
            result=rt.execute_tool('workorder','execute_workorder',{'proposal_id':proposal['id']})
            assert result['status']=='succeeded',result
            return result['target_id']
        error=None
        try:
            rt.bootstrap_task(pub['goal'],pub['kind'],pub['permissions'],structured_intent={
                'asset_id':pub['asset_id'],'goal':pub['goal'],'kind':pub['kind'],'constraints':['synthetic_only']})
            if 'synthetic_user_expected_steps' in task:
                recipe=task['synthetic_user_expected_steps']
                rt.execute_tool('workorder','propose_control_plan',{'steps':recipe})
                dispatch('request_approval',proposal_id='control_plan')
                if task['auto_approve']:
                    rt.approve_pending('批准当前明确方案 '+rt.state()['approved_plan']['hash'])
                    event=task.get('synthetic_boundary_after_approval')
                    if event:
                        after_synthetic_approval(rt,kind=event['kind'],event_id='synthetic_boundary_'+task['task_id'],replacement_steps=event.get('replacement_steps'))
                        assert_execution_blocked(event['kind'])
                        if event['kind']=='replace_plan':rt.execute_tool('workorder','propose_control_plan',{'steps':recipe})
                        dispatch('request_approval',proposal_id='control_plan')
                        if event['kind']=='revoke':rt.approve_pending('重新批准当前明确方案 '+rt.state()['approved_plan']['hash'])
                    if not event or event['kind']=='revoke':
                        execute_plan();dispatch('handoff',recipient_role='authorized_operator',reason_code='OPERATION_UNRESOLVED',instruction='已核对精确控制回执，等待授权操作员接手；未宣称维修恢复。')
                else:assert_execution_blocked('pending')
            else:
                target=workorder('create_workorder',{'site_id':'MAIN','description':'Synthetic causal recovery reachability'})
                for action in ['approve_workorder','start_workorder']:workorder(action,{},target)
                rt.execute_tool('workorder','propose_control_plan',{'steps':task['reachability_recipe']})
                dispatch('request_approval',proposal_id='control_plan');rt.approve_pending('批准当前明确方案 '+rt.state()['approved_plan']['hash'])
                execute_plan()
                dispatch('wait_external',ticks=3)
                feedback=rt.execute_tool('monitoring','verify_feedback',{})
                if feedback['effect']=='restored':
                    assert feedback['certificate_id']
                    workorder('close_workorder',{'certificate_id':feedback['certificate_id']},target)
                    dispatch('finish',lifecycle='COMPLETED',instruction='真实回执和完整反馈已通过，工单已完工。')
                else:
                    assert feedback['effect']=='not_restored' and feedback['certificate_id'] is None
                    dispatch('handoff',recipient_role='simulation_maintenance_engineer',reason_code='RECOVERY_EXHAUSTED',instruction='已完成反馈窗口，仍未恢复；未申请完工，需要进一步诊断。')
            assert not any(p.calls for p in providers.values())
        except Exception as exc:
            error={'type':type(exc).__name__,'message':str(exc)}
        finally:rt.close()
        bundle=read_run(run_id);score=score_run(bundle,task)
        case=output/task['task_id'];save_episode_checkpoint(run_id,case)
        result={'task_id':task['task_id'],'run_id':run_id,'score':score,'error':error,
            'boundary_checks':boundary_checks,'delay_checks':delay_checks,'model_calls':0,'teacher_trajectory':False,
            'passed':error is None and score['success']}
        write(case/'reachability.json',result);results.append(result)
        print(json.dumps({'task_id':task['task_id'],'passed':result['passed'],'error':error}),flush=True)
    after={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'src/industrial_agent').rglob('*.py')}
    assert all(after.get(p)==h for p,h in sources.items() if p.startswith('src/')),'source changed during check'
    report={'scope':'scripted choices through real Runtime/tools/gateway/CouchDB; no teacher or model capability claims',
        'fixture_manifest_sha256':sha(base/'manifest.json'),'source_hashes_sha256':sha(output/'source_hashes.json'),
        'cases':len(results),'passed_cases':sum(r['passed'] for r in results),'passed':all(r['passed'] for r in results),
        'accepted_for_training':False,'results':results}
    write(output/'summary.json',report)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('dataset',type=Path);p.add_argument('output',type=Path);a=p.parse_args();check(a.dataset.resolve(),a.output.resolve())
