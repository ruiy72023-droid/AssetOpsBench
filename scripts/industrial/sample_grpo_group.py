"""Actual sequential local-policy multi-turn episodes with live frozen experts.

Run ONLY after SFT/dev selection. No teacher labels, no expert cache, no silent
short episode caps. This script samples; update_grpo_group performs the update.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.audit import ROOT,save
from industrial_agent.backends import LocalHTTPBackend
from industrial_agent.provider import Provider
from industrial_agent.synthetic_user_policy import should_auto_approve
from industrial_agent.runtime import Runtime
from industrial_agent.environment.run import RunEnvironment
from industrial_agent.rag.client import RagClient
from industrial_agent.benchmark import read_run,score_run,verified_unknown_milestone
from industrial_agent.state.store import digest
from industrial_agent.training.provenance import policy_version


def main():
    from legacy_training_guard import check
    check()
    p=argparse.ArgumentParser();p.add_argument('--dataset',required=True);p.add_argument('--task-id',required=True);p.add_argument('--adapter',required=True);p.add_argument('--selection',required=True);p.add_argument('--parent-update');p.add_argument('--output',required=True);p.add_argument('--G',type=int,default=4,choices=[4,8]);p.add_argument('--seed',type=int,default=73);p.add_argument('--port',type=int,default=18082);p.add_argument('--reward',choices=['terminal','milestone'],default='terminal');p.add_argument('--context-profile');args=p.parse_args()
    selection=json.loads(Path(args.selection).read_text())
    current=policy_version(args.adapter);initial=selection.get('selected_adapter_policy_version')
    if current!=initial:
        parent=json.loads(Path(args.parent_update).read_text()) if args.parent_update else {}
        if parent.get('next_policy_version')!=current or parent.get('origin_sft_policy_version')!=initial:raise ValueError('current RL policy must have a verified update chain from selected SFT')
    if not selection.get('dev_evaluated'):raise ValueError('real dev-selected SFT origin required')
    if not selection.get('sft_improved_or_diagnosed'):raise ValueError('resolve SFT quality issues before adding GRPO')
    profile=json.loads(Path(args.context_profile).read_text()) if args.context_profile else None
    profile_sha=hashlib.sha256(Path(args.context_profile).read_bytes()).hexdigest() if args.context_profile else None
    if selection.get('selected_context_profile_sha256')!=profile_sha:raise ValueError('sampling context profile differs from selected SFT/dev protocol')
    base=Path(args.dataset)
    public=next(t for t in map(json.loads,(base/'public.jsonl').read_text().splitlines()) if t['task_id']==args.task_id)
    task=next(t for t in map(json.loads,(base/'private.jsonl').read_text().splitlines()) if t['task_id']==args.task_id)
    if task['split']!='train':raise ValueError('GRPO can only sample training tasks')
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
    server_log=(out/'server.log').open('w')
    command=['/opt/industrial-envs/env-train/bin/python','-u',str(ROOT/'scripts/industrial/serve_local_coordinator.py'),'--adapter',args.adapter,'--port',str(args.port),'--context',str(profile['context'] if profile else 32768),'--audit',str(out/'server.jsonl')]
    if args.context_profile:command+=['--context-profile',str(Path(args.context_profile).resolve())]
    server=subprocess.Popen(command,stdout=server_log,stderr=subprocess.STDOUT)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));rag=None;episodes=[]
    try:
        while True:
            if server.poll() is not None:raise RuntimeError('own policy server exited; inspect log')
            try:
                health=json.load(opener.open(f'http://127.0.0.1:{args.port}/health',timeout=2));break
            except OSError:time.sleep(.5)
        version=policy_version(args.adapter)
        if health['policy_version']!=version:raise ValueError('wrong policy server')
        if health.get('context_profile')!=profile:raise ValueError('wrong sampling position/context configuration')
        rag=RagClient(device='cuda:0',log_path=str(out/'rag.log'))
        for index in range(args.G):
            run_id='env_rl_'+digest([str(out),version,index])[:20]
            env=RunEnvironment(run_id);st,sim=env.initialize(task['scenario']);st.close();sim.close()
            providers={r:Provider(MODELS['experts'],env.root/(r+'.api.jsonl')) for r in ('monitoring','knowledge','workorder')}
            providers['coordinator']=LocalHTTPBackend(health['model'],f'http://127.0.0.1:{args.port}/v1',env.root/'coordinator.local.jsonl',generation_options={'temperature':1.0,'top_p':1.0,'seed':args.seed+index,'return_action_logprobs':True})
            runtime=Runtime(run_id,rag=rag,providers=providers)
            try:
                runtime.bootstrap_task(public['goal'],public['kind'],public['permissions'],structured_intent={'asset_id':public['asset_id'],'goal':public['goal'],'kind':public['kind'],'constraints':['synthetic_only']})
                state=runtime.run()
                while should_auto_approve(task,state):
                    q=state['pending_question'];runtime.event('synthetic_user_approval',proposal_hash=q['proposal_hash'],synthetic=True)
                    runtime.approve_pending('批准当前明确方案 '+q['proposal_hash']);state=runtime.run()
            finally:runtime.close()
            bundle=read_run(run_id);verdict=score_run(bundle,task)
            log=[json.loads(x) for x in (env.root/'coordinator.local.jsonl').read_text().splitlines()]
            requests={x['request']:x for x in log if x['kind']=='local_request'};turns=[]
            for entry in log:
                if entry['kind']!='local_raw_response':continue
                request=requests[entry['request']]['payload'];messages=request['messages']
                if not messages[0]['content'].startswith('You are the coordinator of four synthetic industrial agents.'):continue
                t=entry['data'].get('token_provenance')
                if not t or t.get('policy_version')!=version or 'old_logps' not in t:raise ValueError('missing exact behavior-policy token provenance')
                turns.append(t)
            cost=min(1.,bundle['state']['budget']['tokens']/4_000_000.)
            reward=(10. if verdict['success'] else -5.)-cost-5*(verdict['duplicate_receipts']+verdict['duplicate_goal_effects'])-2*verdict['illegal_proposals']
            milestone=0.
            if args.reward=='milestone':
                docs=[e for e in bundle['state']['evidence'].values() if e['source_tool']=='search_fault_docs']
                if docs:milestone+=.5
                if verified_unknown_milestone(bundle):milestone+=.5
                if bundle['state']['completion_certificates'] and verdict['checks'].get('actual_feedback_restored'):milestone+=1.
            episode={'run_id':run_id,'initial_scenario_hash':digest([task['scenario'],public]),'policy_version':version,'turns':turns,
                     'reward':reward+milestone,'reward_parts':{'terminal_and_penalties':reward,'milestones':milestone},
                     'independent_reward_verified':True,'verdict':verdict,'local_sampling_seed':args.seed+index}
            save(out/(f'episode_{index}.json'),episode);episodes.append(episode)
            print(json.dumps({'episode':index,'success':verdict['success'],'reward':episode['reward'],'turns':len(turns)}),flush=True)
        save(out/'group.json',{'source':'on_policy_live_api_experts','expert_model':MODELS['experts'],'policy_version':version,'training_seed':args.seed,'G':args.G,
                               'origin_sft_policy_version':initial,'reward_configuration':args.reward,'beta':0,'episodes':episodes,'sequential_sampling_no_updates_within_group':True,
                               'context_profile':profile,'context_profile_sha256':profile_sha})
    finally:
        if rag:rag.close()
        server.terminate()
        try:server.wait(timeout=20)
        except subprocess.TimeoutExpired:server.kill();server.wait()
        server_log.close()

if __name__=='__main__':main()
