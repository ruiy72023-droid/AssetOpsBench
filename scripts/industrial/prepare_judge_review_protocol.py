"""Validate v2 fixture corpus and prepare real finish inputs; never call API."""
import argparse,hashlib,json,sys
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent import judge_review_protocol as p


def main():
    cli=argparse.ArgumentParser();cli.add_argument('--output',required=True);args=cli.parse_args()
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    corpus=ROOT/'data/industrial/judge_review_protocol_v2_fixtures.json';fixtures=json.loads(corpus.read_text());checks=[];fixture_requests=[]
    for index,case in enumerate(fixtures['cases']):
        packet=p.build_packet(case['row'],index,case['decision_snapshot']);facts=p.assess_necessary_conditions(packet)
        assert facts['minimum_disposition']==case['expected_minimum_disposition']
        request=p.render_request(packet)
        assert 'minimum_disposition' not in request['body']['messages'][1]['content']
        fixture_requests.append({'fixture_id':index,'request':request})
        checks.append({'fixture_id':index,'name':case['name'],'expected':case['expected_minimum_disposition'],'actual':facts['minimum_disposition'],'local_validator_passed':True,'remote_judge_passed':False})
    (out/'fixture_requests.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in fixture_requests))
    (out/'fixture_validation.json').write_text(json.dumps(checks,indent=2)+'\n')
    base=ROOT/'artifacts/industrial/shared_teacher_v4_filtered_candidate_v1_20261105';raw=(base/'sft_data/train.jsonl').read_bytes();manifest=json.loads((base/'sampling_manifest_candidate.json').read_text())
    if hashlib.sha256(raw).hexdigest()!=manifest['candidate_data_sha256']:raise p.EvidenceIntegrityError('candidate source hash mismatch')
    rows=[json.loads(x) for x in raw.splitlines()];prepared=[];statuses=Counter()
    for sample in manifest['samples']:
        index=sample['candidate_row_0based'];row=rows[index]
        if row['sample_hash']!=sample['sample_hash']:raise p.EvidenceIntegrityError('sample mapping mismatch')
        action=json.loads(row['completion'])['action']
        if action!='finish':
            prepared.append({'row':index,'action':action,'status':'deferred_requires_action_specific_protocol','not_auto_accepted':True});statuses['deferred_requires_action_specific_protocol']+=1;continue
        try:
            snapshot=p.load_decision_snapshot(row);packet=p.build_packet(row,index,snapshot);request=p.render_request(packet);facts=p.assess_necessary_conditions(packet)
            directory=out/('row_'+str(index));directory.mkdir()
            for filename,data in [('packet.json',packet),('request.json',request),('local_conditions_not_sent.json',facts),('source_binding_not_sent.json',{'source_trace':row['source_trace'],'source_state_version':row['source_state_version'],'snapshot_sha256':p.digest(snapshot['snapshot']) if snapshot else None,'sample_hash':row['sample_hash']})]:
                (directory/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
            prepared.append({'row':index,'action':action,'goal_kind':packet['goal_kind'],'status':request['status'],'input_reserved_bytes':request['input_reserved_bytes'],'local_disposition':facts['minimum_disposition'],'packet_sha256':packet['packet_sha256'],'no_remote_acceptance':True})
            statuses[request['status']]+=1
        except p.EvidenceIntegrityError as error:
            prepared.append({'row':index,'action':action,'status':'isolated_integrity_error','error':str(error)});statuses['isolated_integrity_error']+=1
    report={'protocol':p.descriptor(),'source_candidate_sha256':manifest['candidate_data_sha256'],'fixture_corpus_sha256':hashlib.sha256(corpus.read_bytes()).hexdigest(),
        'synthetic_cases_local_validated':len(checks),'synthetic_disposition_counts':dict(Counter(x['actual'] for x in checks)),
        'sample_total':len(prepared),'sample_statuses':dict(statuses),'samples':prepared,
        'paid_calls':0,'remote_v2_positive_negative_acceptance':False,'candidate_accepted':False,'same_protocol_old6_not_relabelled':True}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('protocol','samples')},ensure_ascii=False))
if __name__=='__main__':main()
