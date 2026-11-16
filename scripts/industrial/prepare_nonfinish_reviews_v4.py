"""Read-only preparation of all non-finish common sample packets. No API calls."""
import argparse,collections,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent import judge_nonfinish_protocol_v4 as p,judge_review_protocol as common
LEGACY_ISOLATED={803,984,1200,1171}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args();out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    source=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105';raw=(source/'sft_data/train.jsonl').read_bytes();manifest=json.loads((source/'sampling_manifest_candidate.json').read_text())
    if hashlib.sha256(raw).hexdigest()!=manifest['candidate_data_sha256']:raise common.EvidenceIntegrityError('candidate dataset SHA mismatch')
    rows=[json.loads(x) for x in raw.splitlines()];results=[]
    for sample in manifest['samples']:
        index=sample['candidate_row_0based'];row=rows[index]
        if row['sample_hash']!=sample['sample_hash']:raise common.EvidenceIntegrityError('sample map mismatch')
        action=json.loads(row['completion'])['action']
        if action=='finish':continue
        packet=p.build_packet(row,index);facts=p.assess(packet);request=p.render_request(packet)
        if packet['original_actor_visible_state']!=json.loads(row['messages'][-1]['content']):raise common.EvidenceIntegrityError('original state changed')
        if 'minimum_disposition' in request['body']['messages'][1]['content']:raise common.EvidenceIntegrityError('local verdict leaked to Judge')
        path=out/('row_'+str(index));path.mkdir()
        for filename,data in [('packet.json',packet),('request.json',request),('local_conditions_not_sent.json',facts),('source_binding_not_sent.json',{'sample_hash':row['sample_hash'],'source_trace':row['source_trace'],'source_state_version':row['source_state_version']})]:
            (path/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        status='legacy_oversized_isolated' if index in LEGACY_ISOLATED else request['status']
        results.append({'row':index,'action':action,'status':status,'measured_input_bytes':request['input_reserved_bytes'],
            'necessary_conditions_only':facts['minimum_disposition'],'packet_sha256':packet['packet_sha256'],'not_semantically_accepted':True})
    if len(results)!=24 or {x['row'] for x in results if x['row'] in LEGACY_ISOLATED}!=LEGACY_ISOLATED:raise common.EvidenceIntegrityError('common sample coverage mismatch')
    report={'protocol':p.descriptor(),'candidate_data_sha256':manifest['candidate_data_sha256'],'samples':results,
        'action_counts':dict(collections.Counter(x['action'] for x in results)),'status_counts':dict(collections.Counter(x['status'] for x in results)),
        'necessary_condition_counts':dict(collections.Counter(x['necessary_conditions_only'] for x in results)),
        'legacy_oversized_rows_retained':sorted(LEGACY_ISOLATED),'synthetic_semantic_passes':0,'remote_calls':0,
        'remote_protocol_accepted':False,'candidate_accepted':False,'training_accepted':False}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ('samples','protocol')},ensure_ascii=False))
if __name__=='__main__':main()
