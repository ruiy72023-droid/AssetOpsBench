"""Prepare bounded Judge jobs without network, hidden fields, or truncation."""
import argparse
import hashlib
import json
from pathlib import Path
from audit_teacher_semantics import pack
from industrial_agent.api_config import MODELS, API, provenance
from industrial_agent.api_sizing import input_bytes
from industrial_agent.config import load_budget


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--manifest',required=True);p.add_argument('--output',required=True)
    p.add_argument('--source-data',help='Original data required to verify a candidate old/new row mapping')
    p.add_argument('--max-calls',type=int,default=20);p.add_argument('--batch-token-limit',type=int,default=500000);a=p.parse_args()
    if not 1<=a.max_calls<=20 or not 1<=a.batch_token_limit<=500000:raise ValueError('cannot expand controlled batch caps')
    source=Path(a.data).read_bytes();manifest=json.loads(Path(a.manifest).read_text());sha=hashlib.sha256(source).hexdigest()
    if 'candidate_data_sha256' in manifest:
        if manifest['candidate_data_sha256']!=sha or not a.source_data:raise ValueError('candidate hash or original mapping source missing')
        original=Path(a.source_data).read_bytes()
        if hashlib.sha256(original).hexdigest()!=manifest['source_data_sha256']:raise ValueError('original mapping source hash mismatch')
        original_rows=[json.loads(x) for x in original.splitlines()]
        candidate_rows=[json.loads(x) for x in source.splitlines()]
        mapped=[];seen=set()
        for sample in manifest['samples']:
            old=sample['source_row_0based'];new=sample['candidate_row_0based']
            if new in seen or candidate_rows[new]!=original_rows[old] or candidate_rows[new]['sample_hash']!=sample['sample_hash']:
                raise ValueError('candidate row identity/mapping mismatch')
            seen.add(new);mapped.append({**sample,'row_0based':new})
        manifest={**manifest,'data_sha256':sha,'group_samples':mapped,
                  'anomaly_cluster_representatives':json.loads(Path(manifest['source_sampling_manifest']).read_text())['anomaly_cluster_representatives']}
    if manifest['data_sha256']!=sha:raise ValueError('source hash mismatch')
    rows=[json.loads(x) for x in source.splitlines()];selected={}
    for item in manifest['group_samples']:
        if item['requires_new_judge_call']:selected[item['row_0based']]={'reason':'stratified_group','sample_hash':item['sample_hash']}
    # Source-confirmed anomaly clusters already have trace/SQLite adjudication.
    # Preserve them for local review; do not pay to rediscover established errors.
    local_anomalies=manifest['anomaly_cluster_representatives']
    # Public decision inputs and supervised action only. No future/private truth.
    system='Review this public industrial coordinator state and its supervised action. Return compact JSON with row, verdict (acceptable/error/uncertain), reason and exact evidence references. Do not invent missing evidence. Draft proposal is not executed business write. Canonical operation receipts govern status; stale expert summaries do not override them. Never infer real-plant maintenance effect. Keep reason below 400 characters.'
    jobs=[];used=0;admitted=0;maximum=load_budget()[0]['generation']['judge_max_new_tokens']
    for index,meta in selected.items():
        row=rows[index]
        if row['split']!='train' or row['sample_hash']!=meta['sample_hash']:raise ValueError('row identity mismatch')
        messages=[{'role':'system','content':system},{'role':'user','content':json.dumps(pack([(index,row)]),ensure_ascii=False,separators=(',',':'))}]
        # Same conservative reservation units as project guard, not a measured GLM token count.
        body={'model':MODELS['judge'],'max_tokens':maximum,'stream':False,'temperature':0,**API['generation'],'response_format':{'type':'json_object'}}
        from industrial_agent.deepseek_transport import normalize_body
        body=normalize_body(body)
        size=input_bytes(messages,body);reservation=size+maximum
        status='eligible_pending_provider_cap_validation'
        if size>64000:status='deferred_input_limit_requires_source_review_no_truncation'
        elif admitted>=a.max_calls or used+reservation>a.batch_token_limit:status='deferred_batch_reservation_limit'
        else:admitted+=1;used+=reservation
        jobs.append({'row_0based':index,**meta,'status':status,'input_bytes_with_overhead':size,'reserved_token_estimate':reservation,
                     **body,'messages':messages})
    out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
    (out/'jobs.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in jobs))
    report={'data_sha256':sha,'manifest_sha256':hashlib.sha256(Path(a.manifest).read_bytes()).hexdigest(),'selected_unique_rows':len(jobs),
            'eligible_rows':admitted,'reserved_token_estimate':used,'source_confirmed_anomaly_clusters_local_only':len(local_anomalies),'reservation_is_not_measured_token_count':True,
            'paid_api_calls':0,'api_enabled':False,'provider_total_reasoning_cap_validated':False,'api':provenance(),
            'verified_sample_mappings':len(manifest['group_samples']),
            'historical_review_reuse_count':sum(not s['requires_new_judge_call'] for s in manifest['group_samples']),
            'historical_review_policy':'Prior gateway GLM-5.3 reviews remain historical evidence, not newly validated deepseek-flash reviews; calibration/acceptance remains pending.',
            'status':'prepared only; no acceptance; oversized and excess jobs deferred, never clipped',
            'by_status':{s:sum(j['status']==s for j in jobs) for s in sorted({j['status'] for j in jobs})}}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
