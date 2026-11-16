"""Industrial environment RPC worker for verl's public AgentLoop interface.

Runs in env-app, so rollout/training dependencies never alter the app or the
reference environment. Each worker owns one fresh namespace and one SQLite
connection on its main thread. This implements environment transitions and
independent rewards, never policy gradients or optimizer updates.
"""
import json
from pathlib import Path
import sys
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.audit import ROOT,save
from industrial_agent.benchmark import read_run,score_run,verified_unknown_milestone
from industrial_agent.budget import BudgetExhausted
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.provider import Provider
from industrial_agent.rag.client import RagClient
from industrial_agent.synthetic_user_policy import should_auto_approve
from industrial_agent.runtime import Runtime,parse_json
from industrial_agent.decision_contract import compact_error
from industrial_agent.schemas import Action


class NeverCoordinator:
    def chat(self,*args,**kwargs):raise AssertionError('verl owns the coordinator policy; no API fallback')


def main():
    runtime=rag=task=None;closed=False;artifact=None
    def pause(reason):
        state=runtime.state()
        if state['lifecycle']=='RUNNING':runtime.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,lifecycle='FAILED_BLOCKED',outcome={'reason':reason,'framework':'verl'})
    try:
        for line in sys.stdin:
            request=json.loads(line)
            try:
                command=request['command']
                if command=='initialize':
                    if runtime:raise ValueError('one fresh namespace per framework episode; no reset/reinit')
                    dataset=(ROOT/request.get('dataset','data/industrial/benchmark_v4')).resolve()
                    public={x['task_id']:x for x in map(json.loads,(dataset/'public.jsonl').read_text().splitlines())}
                    private={x['task_id']:x for x in map(json.loads,(dataset/'private.jsonl').read_text().splitlines())}
                    task=private[request['task_id']];p=public[task['task_id']]
                    if task['split']!=request['split']:raise ValueError('framework task split mismatch')
                    if request['reward_mode'] not in {'terminal','milestone'}:raise ValueError('unknown reward configuration')
                    run_id='env_verl_'+uuid.uuid4().hex[:24];env=RunEnvironment(run_id)
                    store,sim=env.initialize(task['scenario']);store.close();sim.close()
                    rag=RagClient(device=request.get('rag_device','cuda:0'),log_path=str(env.root/'rag.log'))
                    providers={role:Provider(MODELS['experts'],env.root/(role+'.api.jsonl')) for role in ('monitoring','knowledge','workorder')};providers['coordinator']=NeverCoordinator()
                    runtime=Runtime(run_id,rag=rag,providers=providers)
                    runtime.bootstrap_task(p['goal'],p['kind'],p['permissions'],structured_intent={'asset_id':p['asset_id'],'goal':p['goal'],'kind':p['kind'],'constraints':['synthetic_only']})
                    artifact=Path(request['artifact_root']).resolve()/run_id;artifact.mkdir(parents=True,exist_ok=False)
                    runtime.event('verl_environment_initialized',policy_version=request['policy_version'],protocol='verl_native_conversation_v2',split=task['split'],reward_mode=request['reward_mode'],dataset=str(dataset),dataset_manifest_sha256=__import__('hashlib').sha256((dataset/'manifest.json').read_bytes()).hexdigest(),synthetic_approval_policy='preserve_waiting_and_no_write_goals')
                    result={'run_id':run_id,'view':runtime.public_state(),'initial_scenario_hash':__import__('hashlib').sha256(json.dumps(task['scenario'],sort_keys=True).encode()).hexdigest(),'action_schema':Action.model_json_schema()}
                elif command=='step':
                    if not runtime or closed:raise ValueError('no active environment')
                    if any(type(request[k]) is not int or request[k]<1 for k in ('input_tokens','output_tokens')):raise ValueError('actual positive framework token counts required')
                    runtime.meter.add(coordinator_steps=1,api_calls=1,tokens=request['input_tokens']+request['output_tokens'])
                    version=request['view_version'];runtime.event('coordinator_input',messages=request['messages'],context_state_version=version,protocol='verl_native_conversation_v1')
                    runtime.event('coordinator_output',message={'role':'assistant','content':request['content']},context_state_version=version,policy_version=request['policy_version'])
                    try:
                        action=Action.model_validate(parse_json(request['content']));runtime.event('coordinator_action',action=action.model_dump(),context_state_version=version)
                        dispatched=runtime.dispatch(action,version);runtime.last_error=None;runtime.event('action_result',action=action.action,result=dispatched)
                    except BudgetExhausted:raise
                    except Exception as error:
                        runtime.last_error={'error_kind':type(error).__name__,'error':compact_error(error)};runtime.event('action_rejected',**runtime.last_error)
                    state=runtime.state();question=state.get('pending_question') or {}
                    if should_auto_approve(task,state):
                        runtime.event('synthetic_user_approval',proposal_hash=question['proposal_hash'],synthetic=True)
                        runtime.approve_pending('批准当前明确方案 '+question['proposal_hash'])
                    result={'view':runtime.public_state()}
                elif command=='finalize':
                    if closed:raise ValueError('episode already finalized')
                    if request.get('reason'):pause(request['reason'])
                    elif runtime.state()['lifecycle']=='RUNNING':pause('framework episode ended before authorized goal')
                    runtime.close();closed=True
                    bundle=read_run(runtime.env.run_id);verdict=score_run(bundle,task)
                    state=bundle['state'];question=state.get('pending_question') or {};plan=state.get('approved_plan') or {};proposal=state.get('proposal') or {}
                    if task['requirements'].get('current_control_plan'):
                        verdict['checks']['current_control_plan']=plan.get('initial_rev')==bundle['device']['_rev'] and len(plan.get('steps',[]))==4 and question.get('proposal_hash')==plan.get('hash')
                    if task['requirements'].get('canonical_approval'):
                        verdict['checks']['canonical_approval']=bool(proposal) and question.get('kind')=='workorder_approval' and question.get('proposal_hash')==proposal.get('hash')
                    verdict['success']=all(verdict['checks'].values())
                    cost=min(1.,verdict['budget']['tokens']/4_000_000.)
                    reward=(10. if verdict['success'] else -5.)-cost-5*(verdict['duplicate_receipts']+verdict['duplicate_goal_effects'])-2*verdict['illegal_proposals']
                    milestone=0.
                    if request['reward_mode']=='milestone':
                        if any(e['source_tool']=='search_fault_docs' for e in bundle['state']['evidence'].values()):milestone+=.5
                        if verified_unknown_milestone(bundle):milestone+=.5
                        if bundle['state']['completion_certificates'] and verdict['checks'].get('actual_feedback_restored'):milestone+=1.
                    save(artifact/'raw.json',bundle);save(artifact/'verdict.json',verdict)
                    from checkpoint_episode import save_episode_checkpoint
                    save_episode_checkpoint(runtime.env.run_id,artifact/'checkpoint')
                    result={'run_id':runtime.env.run_id,'reward':reward+milestone,'reward_parts':{'terminal_and_penalties':reward,'milestones':milestone},'independent_reward_verified':True,'verdict':verdict,'artifact':str(artifact)}
                else:raise ValueError('unknown framework environment command')
                response={'ok':True,'result':result}
            except BudgetExhausted as error:
                state=runtime.state();runtime.store.update_task('task',state['state_version'],event_id=uuid.uuid4().hex,lifecycle='BUDGET_EXHAUSTED',outcome={'reason':str(error)})
                response={'ok':True,'result':{'view':runtime.public_state()}}
            except Exception as error:response={'ok':False,'kind':type(error).__name__,'reason':str(error)}
            print(json.dumps(response,ensure_ascii=False,separators=(',',':')),flush=True)
    finally:
        if runtime and not closed:
            pause('framework worker disconnected; original effects and budgets retained');runtime.close()
        if rag:rag.close()


if __name__=='__main__':main()
