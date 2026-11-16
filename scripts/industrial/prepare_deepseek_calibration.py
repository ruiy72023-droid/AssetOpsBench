"""Prepare same-provider sample jobs and three calibration cases offline."""
from pathlib import Path
import json,hashlib,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from audit_teacher_semantics import pack
from industrial_agent.api_config import MODELS
from industrial_agent.api_sizing import input_bytes
from industrial_agent.expert_context import intern_messages,restore_messages,semantic_messages

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'artifacts/industrial/deepseek_calibration_20261108'

def main():
    directory=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105'
    raw=(directory/'sft_data/train.jsonl').read_bytes();manifest=json.loads((directory/'sampling_manifest_candidate.json').read_text())
    assert hashlib.sha256(raw).hexdigest()==manifest['candidate_data_sha256']
    data=[json.loads(l) for l in raw.splitlines()]
    old=ROOT/'artifacts/industrial/api_efficiency_audit_20261108/controlled_candidate_judge_batch_final_v2/jobs.jsonl'
    system=json.loads(old.read_text().splitlines()[0])['messages'][0]['content']+' Return evidence_refs as a list of actual evidence IDs, not pool keys.'
    jobs=[]
    for sample in manifest['samples']:
        index=sample['candidate_row_0based'];row=data[index];assert row['sample_hash']==sample['sample_hash']
        messages=[{'role':'system','content':system},{'role':'user','content':json.dumps(pack([(index,row)]),ensure_ascii=False,separators=(',',':'))}]
        body={'model':MODELS['judge'],'messages':messages,'stream':False,'thinking':{'type':'enabled'},'reasoning_effort':'max','max_tokens':8192,'response_format':{'type':'json_object'}}
        measured=input_bytes(messages,{k:v for k,v in body.items() if k!='messages'})
        wire,codec=intern_messages(messages)
        assert semantic_messages(restore_messages(wire))==semantic_messages(messages)
        encoded=input_bytes(wire,{k:v for k,v in body.items() if k!='messages'})
        # A second reference layer is deliberately not sent without comprehension evidence.
        payload=json.loads(messages[1]['content'])
        jobs.append({'row_0based':index,'sample_hash':sample['sample_hash'],'group':sample['group'],
            'messages':messages,'input_bytes':measured,'max_tokens':8192,
            'status':'eligible' if measured<=64000 else 'isolated_full_context_oversize',
            'allowed_evidence_ids':sorted(payload['decisions'][0]['state_field_refs']['evidence']),
            'local_lossless_codec':{**codec,'input_bytes_if_applied':encoded},
            'context_field_sizes':{k:len(json.dumps(v,ensure_ascii=False).encode()) for k,v in payload['pool'].items()}})
    eligible=sorted([j for j in jobs if j['status']=='eligible'],key=lambda j:j['input_bytes'])
    cases=[eligible[0],eligible[len(eligible)//2],eligible[-1]]
    OUT.mkdir(parents=True,exist_ok=True)
    for name,value in [('sample_jobs.json',jobs),('review_cases.json',cases)]:
        p=OUT/name
        if p.exists() and json.loads(p.read_text())!=value:raise RuntimeError('prepared artifact exists with different content')
        p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    report={'candidate_sha256':manifest['candidate_data_sha256'],'samples':len(jobs),'eligible':len(eligible),
        'oversized':len(jobs)-len(eligible),'isolated_rows':[j['row_0based'] for j in jobs if j['status']!='eligible'],
        'calibration_rows':[j['row_0based'] for j in cases],'calibration_input_bytes':[j['input_bytes'] for j in cases],
        'no_evidence_removed':True,'no_paid_requests':True,'all27_deepseek_common_sample_pending':True}
    (OUT/'preparation_summary.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
