"""Extract verified teacher decisions; never supervise expert/tool/user turns."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.audit import save
from industrial_agent.schemas import Action
from industrial_agent.runtime import parse_json


def main():
    p=argparse.ArgumentParser();p.add_argument('--episodes',required=True);p.add_argument('--output',required=True);args=p.parse_args()
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    manifests=json.loads(Path(args.episodes).read_text());samples=[];episodes=[];seen=set();excluded=[];coverage={};goals=set()
    expected_groups=sorted({e['group'] for e in manifests['episodes']})
    protocol=json.loads(Path(manifests['protocol']).read_text())
    from industrial_agent.api_config import MODELS
    expected_teacher=protocol['coordinator']
    if expected_teacher not in {'DeepSeek-V4-Pro-0813',MODELS['teacher']}:
        raise ValueError('unknown teacher collection protocol')
    for episode in manifests['episodes']:
        if episode['split']!='train':raise ValueError('nontrain episode in collection manifest')
        if episode['teacher_model']!=expected_teacher:raise ValueError('teacher differs from frozen collection protocol')
        if not episode.get('independent_success'):
            excluded.append({'episode_id':episode['episode_id'],'reason':'independent_verifier_failed'});continue
        if Path(episode['trace']).exists():traces=[json.loads(x) for x in Path(episode['trace']).read_text().splitlines()]
        else:
            raw=Path(episode.get('artifact_raw_path') or (Path(args.episodes).parent/(episode['task_id']+'.raw.json')))
            traces=json.loads(raw.read_text())['trace']
        pending={};accepted=[]
        for t in traces:
            if t['kind']=='coordinator_input':pending={'input':t}
            elif t['kind']=='coordinator_output' and pending:
                try:pending['action']=Action.model_validate(parse_json(t['message'].get('content'))).model_dump()
                except Exception:pending={}
            elif t['kind']=='action_rejected':pending={}
            elif t['kind']=='action_result' and 'action' in pending:
                a=pending['action'];context=pending['input'];messages=context['messages']
                visible=json.loads(messages[-1]['content'])
                if a['task_id']!='task' or a['state_version']!=context['context_state_version'] or a['state_version']!=visible['state_version']:
                    raise ValueError('decision provenance/version mismatch')
                forbidden={'responds_to_cleaning','inspection_finding','query_failures','allowed_terminal','private_scenario'}
                def keys(x):
                    if isinstance(x,dict):return set(x).union(*(keys(v) for v in x.values()))
                    if isinstance(x,list):return set().union(*(keys(v) for v in x))
                    return set()
                if keys(visible)&forbidden:raise ValueError('hidden scenario key in teacher input')
                goals.add(visible['goal'])
                completion=json.dumps(a,ensure_ascii=False,separators=(',',':'))
                identity=hashlib.sha256(json.dumps([messages,completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                if identity not in seen:
                    seen.add(identity);accepted.append({'messages':messages,'completion':completion,'split':'train',
                        'episode_id':episode['episode_id'],'group':episode['group'],'teacher_model':episode['teacher_model'],
                        'source_trace':episode['trace'],'source_state_version':a['state_version'],'sample_hash':identity})
                pending={}
        if accepted:
            samples.extend(accepted);episodes.append(episode['episode_id']);coverage[episode['group']]=coverage.get(episode['group'],0)+1
    content=''.join(json.dumps(s,ensure_ascii=False)+'\n' for s in samples)
    (out/'train.jsonl').write_text(content)
    card={'status':'accepted_for_sft' if len(episodes)>=100 and not set(expected_groups)-coverage.keys() else 'insufficient_verified_episodes_or_group_coverage',
          'split':'train','data_sha256':hashlib.sha256(content.encode()).hexdigest(),
          'independent_train_groups':len(coverage),'coverage':coverage,'missing_groups':sorted(set(expected_groups)-coverage.keys()),'distinct_public_goal_texts':len(goals),'source_protocol':str(Path(manifests['protocol']).resolve()),'source_release_sha256':protocol['release_sha256'],'verified_episode_count':len(episodes),'episode_ids':episodes,'decision_count':len(samples),
          'deduplication':'exact input+single-action JSON','excluded':excluded,
          'labels':'completion action tokens only; observations/user/expert/tool text not supervised',
          'teacher_model':expected_teacher,'test_used':False,'semantic_audit':'separate; hard verifier is not a proof of citation entailment'}
    save(out/'data_card.json',card);print(json.dumps({k:card[k] for k in ('status','verified_episode_count','decision_count')}))

if __name__=='__main__':main()
