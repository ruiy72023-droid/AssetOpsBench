"""Offline-only lossless deduplication of repeated evidence metadata."""
import collections,copy,json
from .api_sizing import input_bytes
MARK='__evidence_metadata_compaction_v1__'
RULE=('Evidence metadata compaction: evidence dictionary keys are the original evidence IDs. '
 'Each evidence item inherits fields in evidence_metadata_defaults only when that field is absent; explicit fields override defaults. '
 'For IDs listed in source_version_equals_content_hash_ids, source_version is exactly that item’s content_hash. '
 'No evidence content, original version, hash, or visibility is changed; not_expanded remains unavailable and must not be cited.')

def compact(body):
    out=copy.deepcopy(body);payload=json.loads(out['messages'][1]['content']);evidence=payload['actor_visible_state']['evidence']
    if MARK in payload or not isinstance(evidence,dict) or not evidence:raise ValueError('invalid evidence map or marker collision')
    defaults={}
    for key in ('asset_id','quality','unit','applicability','source_tool'):
        if all(key in e for e in evidence.values()):
            counts=collections.Counter(json.dumps(e[key],ensure_ascii=False,sort_keys=True,separators=(',',':')) for e in evidence.values());raw,_=counts.most_common(1)[0];defaults[key]=json.loads(raw)
            for e in evidence.values():
                if e[key]==defaults[key]:del e[key]
    same=[]
    for eid,e in evidence.items():
        if e.get('id')!=eid:raise ValueError('evidence identity mismatch')
        del e['id']
        if 'source_version' in e and e['source_version']==e.get('content_hash'):
            same.append(eid);del e['source_version']
    payload[MARK]={'evidence_metadata_defaults':defaults,'source_version_equals_content_hash_ids':sorted(same)};out['messages'][0]['content']+='\n'+RULE;out['messages'][1]['content']=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
    restored=restore(out);expected=copy.deepcopy(body);restored['messages'][1]['content']=json.loads(restored['messages'][1]['content']);expected['messages'][1]['content']=json.loads(expected['messages'][1]['content'])
    if restored!=expected:raise ValueError('metadata roundtrip mismatch')
    return out,input_bytes(out['messages'],{k:v for k,v in out.items() if k!='messages'})

def restore(body):
    out=copy.deepcopy(body);payload=json.loads(out['messages'][1]['content']);meta=payload.pop(MARK);defaults=meta['evidence_metadata_defaults'];same=meta['source_version_equals_content_hash_ids'];evidence=payload['actor_visible_state']['evidence']
    if not isinstance(defaults,dict) or not isinstance(same,list) or len(same)!=len(set(same)) or not set(same).issubset(evidence):raise ValueError('invalid compaction metadata')
    for eid,e in evidence.items():
        if 'id' in e:raise ValueError('unexpected duplicate ID')
        e['id']=eid
        for key,value in defaults.items():
            if key not in e:e[key]=copy.deepcopy(value)
        if eid in same:
            if 'source_version' in e or 'content_hash' not in e:raise ValueError('invalid source version alias')
            e['source_version']=e['content_hash']
    if not out['messages'][0]['content'].endswith('\n'+RULE):raise ValueError('missing codec rule')
    out['messages'][0]['content']=out['messages'][0]['content'][:-len('\n'+RULE)];out['messages'][1]['content']=json.dumps(payload,ensure_ascii=False,separators=(',',':'));return out
