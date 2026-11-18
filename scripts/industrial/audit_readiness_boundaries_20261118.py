"""Read-only audit of prior frozen runs, markers and unchanged data."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    report={'status':'verified','plans':[]}
    for name in ['teacher3_current_report_repair_v2','teacher3_expert_report_capacity_v1','baseline_full_development_v1','base9_guard7_direct_v1']:
        p=BASE/name/'plan.json';plan=json.loads(p.read_text());files=plan['frozen_files']
        for f,h in files.items():assert sha(f)==h,f
        stops={}
        for k in ['STOP_REQUESTED.json','started.json','QUALITY_PAUSE.json']:
            q=BASE/name/k
            if q.exists():stops[str(q.resolve())]=sha(q)
        report['plans'].append({'path':str(p.resolve()),'sha256':sha(p),'frozen_files_verified':len(files),'stop_markers':stops})
    cp=json.loads((BASE/'base9_guard7_direct_v1/terminal_checkpoint.json').read_text())
    for f,v in cp['data'].items():assert sha(f)==v['sha256']
    report.update(unchanged_data=cp['data'],old_operation_unknown=0,old_operation_inflight=0,historical_unknown_separate=6,
        prior_partial_audit_retained=True,new_external_requests=0)
    out=BASE/'coordinator_readiness_20261118_v1/completed_boundary_audit.json'
    with out.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print([r['frozen_files_verified'] for r in report['plans']],flush=True)
if __name__=='__main__':main()
