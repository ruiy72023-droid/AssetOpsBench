"""Audit every frozen SFT decision without changing samples or verdicts."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.schemas import Action, Evidence
from industrial_agent.runtime import parse_json
from industrial_agent.state.store import digest


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def hidden_paths(value,path='$'):
    forbidden={'responds_to_cleaning','inspection_finding','query_failures','private_scenario',
               'allowed_terminals','effect_counts','auto_approve','future_events',
               'delay_ticks','equipment_override','events','event','requirements','scenario',
               'seed','expected_terminal','pending_events','allowed_terminal'}
    found=[]
    if isinstance(value,dict):
        for k,v in value.items():
            if k in forbidden:found.append(path+'.'+k)
            found.extend(hidden_paths(v,path+'.'+k))
    elif isinstance(value,list):
        for i,v in enumerate(value):found.extend(hidden_paths(v,path+f'[{i}]'))
    elif isinstance(value,str) and value.lstrip().startswith(('{','[')):
        try:found.extend(hidden_paths(json.loads(value),path+'.decoded'))
        except ValueError:pass
    return found


def trace_samples(trace):
    pending={};samples={}
    for i,t in enumerate(trace):
        if t['kind']=='coordinator_input':pending={'input':t,'input_index':i}
        elif t['kind']=='coordinator_output' and pending:
            try:pending['action']=Action.model_validate(parse_json(t['message'].get('content'))).model_dump()
            except Exception:pending={}
        elif t['kind']=='action_rejected':pending={}
        elif t['kind']=='action_result' and 'action' in pending:
            completion=json.dumps(pending['action'],ensure_ascii=False,separators=(',',':'))
            identity=hashlib.sha256(json.dumps([pending['input']['messages'],completion],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            samples[identity]={'input_index':pending['input_index'],'result_index':i,
                               'context_state_version':pending['input']['context_state_version']}
            pending={}
    return samples


def projection_matches(compact, original):
    expected=dict(original)
    if compact.get('view_policy')=='last_three_samples_navigation_full_raw_saved_by_reference':
        observations=original.get('observations',[])
        expected.update(observations=observations[-3:],full_observation_count=len(observations),
                        view_policy=compact['view_policy'])
    return all(value==expected.get(k) for k,value in compact.items() if k!='full_content_tool')


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--episodes',required=True)
    p.add_argument('--dataset',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
    manifest=json.loads(Path(a.episodes).read_text());episodes={e['episode_id']:e for e in manifest['episodes']}
    from industrial_agent.api_config import MODELS
    expected_teacher=json.loads(Path(manifest['protocol']).read_text())['coordinator']
    if expected_teacher not in {'DeepSeek-V4-Pro-0813',MODELS['teacher']}:
        raise ValueError('unrecognized frozen teacher provenance')
    private=list(map(json.loads,(Path(a.dataset)/'private.jsonl').read_text().splitlines()))
    specs={e['task_id']:e for e in private}
    groups=defaultdict(set)
    for e in private:groups[e['split']].add(e['group'])
    split_disjoint=all(not groups[x]&groups[y] for x,y in [('train','dev'),('train','test'),('dev','test')])
    cfg=json.loads(Path('configs/industrial/rag_v2.json').read_text())
    corpus={e['id']:e for e in map(json.loads,Path(cfg['corpus']).read_text().splitlines())}
    if sha(cfg['corpus'])!=cfg['corpus_sha256']:raise ValueError('corpus changed')
    seen=set();rows=[];trace_cache={};counts=Counter();seen_evidence=set();text_refs=[];compact_count=0
    active_episode=None;full_evidence={}
    data=Path(a.data).read_bytes()
    for i,line in enumerate(data.splitlines()):
        r=json.loads(line);e=episodes[r['episode_id']];spec=specs[e['task_id']];issues=[]
        action=Action.model_validate_json(r['completion']).model_dump()
        v=json.loads(r['messages'][-1]['content'])
        if r['split']!='train' or spec['split']!='train' or r['group']!=spec['group'] or not e['independent_success']:issues.append('split_or_episode_provenance')
        if any(m['role']=='assistant' for m in r['messages']):issues.append('assistant_in_observation')
        if r['teacher_model']!=e['teacher_model'] or r['teacher_model']!=expected_teacher:issues.append('wrong_teacher')
        identity=hashlib.sha256(json.dumps([r['messages'],r['completion']],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if identity!=r['sample_hash'] or identity in seen:issues.append('hash_or_exact_duplicate')
        seen.add(identity)
        if e['episode_id'] not in trace_cache:
            # Keep only the small provenance map, not a second full trace copy.
            trace=[json.loads(t) for t in Path(e['trace']).read_text().splitlines()]
            trace_cache[e['episode_id']]=trace_samples(trace)
        if active_episode!=e['episode_id']:
            active_episode=e['episode_id'];full_evidence={}
            db=Path(e['trace']).parent/'state.sqlite'
            with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True) as connection:
                for (payload,) in connection.execute('SELECT payload_json FROM task_events ORDER BY state_version'):
                    snap=json.loads(payload).get('snapshot',{})
                    for ev in snap.get('evidence',{}).values():
                        full_evidence[(ev['id'],ev['content_hash'])]=ev
        provenance=trace_cache[e['episode_id']].get(identity)
        if not provenance or provenance['context_state_version']!=action['state_version']:issues.append('trace_label_mismatch')
        if action['task_id']!=v['task_id'] or action['state_version']!=v['state_version'] or r['source_state_version']!=v['state_version']:issues.append('action_state_mismatch')
        hidden=hidden_paths(r['messages'])+hidden_paths(action)
        if hidden:issues.append('hidden_fields')
        for eid,ev in v['evidence'].items():
            Evidence.model_validate(ev)
            if eid!=ev['id'] or ev['asset_id']!=v['asset_id']:issues.append('evidence_identity')
            content=ev['content']
            if isinstance(content,dict) and 'full_content_tool' in content:
                compact_count+=1
                original=full_evidence.get((eid,ev['content_hash']))
                if original is None:
                    issues.append('compact_evidence_unresolvable');continue
                if not projection_matches(content,original['content']):
                    issues.append('compact_projection_mismatch')
                content=original['content']
            semantic={k:x for k,x in content.items() if k not in {'bm25_score','dense_score','reranker_score','retrieval_ranks'}} if ev['source_tool']=='search_fault_docs' and isinstance(content,dict) else content
            if digest(semantic)!=ev['content_hash']:issues.append('evidence_hash')
            if ev['source_tool']=='search_fault_docs':
                key=(eid,ev['content_hash']);seen_evidence.add(key)
                source=corpus.get(ev['source_id'])
                if not source or any(content.get(k)!=source.get(k) for k in ('id','original_text','tables','source_id','source_sha256','pdf_page','section','content_hash','applicability')):issues.append('manual_source_mismatch')
                if source and ev['source_version']!=source['content_hash']:issues.append('manual_source_version')
        refs=[]
        for h in v['hypotheses']:refs+=h['support_ids']+h['contradict_ids']
        for result in v['expert_results'].values():refs+=result.get('evidence_ids',[])
        for node in v['plan_nodes']:refs+=list(node['evidence_versions'])
        if set(refs)-v['evidence'].keys():issues.append('structured_evidence_reference')
        unresolved=sorted(set(re.findall(r'e_[0-9a-f]{24}',action['instruction']))-v['evidence'].keys())
        if unresolved:text_refs.append({'row':i,'episode_id':e['episode_id'],'ids':unresolved})
        counts.update(issues)
        rows.append({'row':i,'episode_id':e['episode_id'],'group':r['group'],'action':action['action'],
                     'sample_hash':identity,'provenance':provenance,'issues':sorted(set(issues)),'hidden_paths':hidden})
    report={'audit_version':'industrial_teacher_audit_v1','data_sha256':hashlib.sha256(data).hexdigest(),
            'samples':len(rows),'episodes':len(trace_cache),'groups':dict(Counter(episodes[e]['group'] for e in trace_cache)),
            'split_groups_disjoint':split_disjoint,'test_data_used_for_training':False,
            'issue_counts':dict(counts),'passed':not counts and split_disjoint,
            'unique_manual_evidence_versions':len(seen_evidence),'unresolved_instruction_evidence_ids':text_refs,
            'compact_evidence_instances_verified_against_sqlite_events':compact_count,
            'exact_duplicate_count':len(rows)-len(seen),'action_counts':dict(Counter(r['action'] for r in rows)),
            'semantic_audit':'separate versioned offline Judge and source-grounded review; this report proves provenance, not entailment',
            'independence_limit':'Episode counts and repeated seeds do not establish independent semantic task families; see measured groups above.',
            'rows':rows}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='rows'},ensure_ascii=False),flush=True)
    if not report['passed']:raise SystemExit('data audit failed; inspect issues without editing frozen data')


if __name__=='__main__':main()
