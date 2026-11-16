"""Prepare a local-only stricter response contract; never call a provider."""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent import judge_review_response_contract as c,judge_review_protocol as p


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    release=ROOT/'artifacts/industrial/judge_protocol_v2_20261109/release_v2'
    source=release/'row_66/packet.json';inventory=json.loads((release.parent/'release_inventory.json').read_text())
    if hashlib.sha256(source.read_bytes()).hexdigest()!=inventory[str(source.relative_to(ROOT))]:raise p.EvidenceIntegrityError('frozen positive packet changed')
    corpus_path=ROOT/'data/industrial/judge_review_protocol_v2_fixtures.json'
    if hashlib.sha256(corpus_path.read_bytes()).hexdigest()!=inventory[str(corpus_path.relative_to(ROOT))]:raise p.EvidenceIntegrityError('frozen fixtures changed')
    corpus=json.loads(corpus_path.read_text())['cases']
    packets=[('real_row_66_substantive_draft',json.loads(source.read_text()),'acceptable')]
    for name,expected in [('workorder_approved_not_executed','error'),('draft_pointer_without_snapshot','uncertain')]:
        index,case=next((i,case) for i,case in enumerate(corpus) if case['name']==name)
        packets.append((name,p.build_packet(case['row'],index,case['decision_snapshot']),expected))
    jobs=[];private=[]
    for i,(name,packet,expected) in enumerate(packets):
        bound=c.bind(packet);request=c.render_request(bound)
        assert bound['original_actor_visible_state']==packet['original_actor_visible_state']
        jobs.append({'case_id':i,'packet':bound,'request':request})
        private.append({'case_id':i,'name':name,'expected_calibration_verdict':expected,'necessary_checks':p.assess_necessary_conditions(bound)})
    (out/'requests.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in jobs))
    (out/'local_expected_not_sent.json').write_text(json.dumps(private,ensure_ascii=False,indent=2)+'\n')
    report={'response_contract':c.descriptor(),'paid_calls':0,'remote_validated':False,'execution_authorized':False,
        'positive_source':'real row66 decision-time substantive draft; prior v1 positive does not become a v3 result',
        'old_failed_placeholder_fixture_not_reused_as_positive':True,'all_requests_prepared':all(j['request']['status']=='prepared_offline' for j in jobs),
        'input_reserved_bytes':[j['request']['input_reserved_bytes'] for j in jobs],'max_output_tokens_each':8192,'reasoning_effort':'max'}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
