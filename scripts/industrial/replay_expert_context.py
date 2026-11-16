"""Offline context-size replay. Never executes historical tools/models or reads keys.

Byte differences are NOT counterfactual billed tokens or accepted trajectories.
Original payloads stay in their existing read-only logs; source archive is lossless.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.expert_context import (intern_messages, restore_messages,
    semantic_messages, expert_view, retrieval_navigation, encoded)
from industrial_agent.api_sizing import input_bytes
from industrial_agent.state.store import digest

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True)
    args=parser.parse_args();out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    attribution=ROOT/'artifacts/industrial/api_forensic_1104_1105_20261108/attribution.json'
    attempts=ROOT/'artifacts/industrial/token_cost_audit_20261105/unique_attempts.jsonl'
    episodes=ROOT/'artifacts/industrial/shared_teacher_v4_20261105/episodes/episodes.json'
    selected=[r for r in json.loads(attribution.read_text())['raw_examples'] if r['phase']=='expert_tool_loop']
    groups={e['run_id']:e['group'] for e in json.loads(episodes.read_text())['episodes']}
    biggest={}
    for line in attempts.open():
        row=json.loads(line);group=groups.get(Path(row['path']).parent.name)
        if group and row['phase']=='expert_tool_loop' and row['usage']:
            if group not in biggest or row['usage']['prompt_tokens']>biggest[group]['usage']['prompt_tokens']:
                biggest[group]={**row,'sample_group':group}
    selected+=list(biggest.values())
    archive={};results=[]
    for row in selected:
        payload=None
        for line in Path(row['path']).open():
            event=json.loads(line)
            if event.get('kind')=='request' and event.get('request')==row['counter'] and event.get('at')==row['at']:
                payload=event['payload'];break
        assert payload is not None
        identity=hashlib.sha256(encoded([payload['model'],row['at'],row['counter'],payload]).encode()).hexdigest()
        assert identity==row['identity']
        original=payload['messages'];options={k:v for k,v in payload.items() if k!='messages'}
        wire,stats=intern_messages(original)
        assert semantic_messages(restore_messages(wire))==semantic_messages(original)
        projected=copy.deepcopy(original);names={};sources=0
        for message in projected:
            for call in message.get('tool_calls') or []:names[call['id']]=call['function']['name']
            if message['role']=='user':
                try:value=json.loads(message['content'])
                except ValueError:continue
                if isinstance(value,dict) and isinstance(value.get('state'),dict):
                    # Role follows log filename; coordinator/Judge are excluded.
                    role=Path(row['path']).name.split('.')[0]
                    value['state']=expert_view(value['state'],role)
                    message['content']=encoded(value)
            if message['role']!='tool' or names.get(message.get('tool_call_id'))!='search_fault_docs':continue
            value=json.loads(message['content'])
            if not isinstance(value,dict) or 'evidence' not in value:continue
            evidence={}
            for chunk in value['evidence']:
                raw=encoded(chunk);sha=hashlib.sha256(raw.encode()).hexdigest()
                archive[sha]=chunk
                assert encoded(archive[sha])==raw
                semantic={k:v for k,v in chunk.items() if k not in
                    {'evidence_id','bm25_score','dense_score','reranker_score','retrieval_ranks'}}
                eid=chunk['evidence_id']
                evidence[eid]={'id':eid,'asset_id':'historical_replay_only','source_tool':'search_fault_docs',
                    'source_id':chunk['id'],'source_version':chunk['content_hash'],'content_hash':digest(semantic),
                    'applicability':chunk.get('applicability',{}),'content':chunk}
                sources+=1
            message['content']=encoded(retrieval_navigation(value,evidence,inline_limit_bytes=4096))
        projected_wire,projection_stats=intern_messages(projected)
        assert semantic_messages(restore_messages(projected_wire))==semantic_messages(projected)
        original_bytes=input_bytes(original,options)
        codec_bytes=input_bytes(wire,options)
        projection_bytes=input_bytes(projected_wire,options)
        results.append({'identity':identity,'path':row['path'],'at':row['at'],'counter':row['counter'],
            'sample_group':row.get('sample_group'),'original_prompt_tokens_reported':row['usage']['prompt_tokens'],
            'original_request_reserved_bytes':original_bytes,'lossless_codec_reserved_bytes':codec_bytes,
            'navigation_plus_codec_reserved_bytes':projection_bytes,
            'lossless_codec_byte_reduction':1-codec_bytes/original_bytes,
            'navigation_plus_codec_byte_reduction':1-projection_bytes/original_bytes,
            'still_exceeds_64000':projection_bytes>64000,'chunk_instances_archived':sources,
            'codec_stats':stats,'projection_stats':projection_stats,'round_trip_verified':True})
    archive_path=out/'source_archive.json';archive_path.write_text(encoded(archive)+'\n')
    # Verify full source strings/tables persisted, not just their directory summaries.
    assert json.loads(archive_path.read_text())==archive
    report={'scope':'historical offline request-size proxy; no new responses, billing or task acceptance',
        'paid_requests':0,'samples':results,'groups':sorted(biggest),
        'units':'UTF-8 complete payload bytes plus the unchanged 1024-byte guard, NOT tokens',
        'limitations':['No Zhipu comprehension, completion rate, token sufficiency or real savings acceptance.',
            'Historical tool schemas/prompts retained; refreshed state and future read calls cannot be simulated here.',
            'Oversized requests remain locally rejected; no automatic truncation, expansion or API retry.'],
        'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (attribution,attempts,episodes)},
        'archive_sha256':hashlib.sha256(archive_path.read_bytes()).hexdigest(),'unique_archived_chunks':len(archive)}
    (out/'replay.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'samples':len(results),'groups':len(biggest),'paid_requests':0,
        'still_oversized':sum(r['still_exceeds_64000'] for r in results)}))


if __name__=='__main__':main()
