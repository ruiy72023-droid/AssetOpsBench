"""Verify actual native odd-tail updates/resume and export a completed checkpoint."""
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'artifacts/industrial/verl_single_route_20261109'
LOCAL=Path('/opt/industrial-training')


def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as stream:
        while block:=stream.read(8*1024*1024):h.update(block)
    return h.hexdigest()


def main():
    logs={name:(LOCAL/(name+'_20261109.log')).read_text() for name in ('verl_tail_diagnostic','verl_tail_resume')}
    rows={name:re.findall(r'step:(\d+) - train/loss:([\d.eE+-]+).*?train/global_tokens:(\d+)',log) for name,log in logs.items()}
    assert [int(r[0]) for r in rows['verl_tail_diagnostic']]==[1,2]
    assert [int(r[2]) for r in rows['verl_tail_diagnostic']]==[80,40]
    assert [int(r[0]) for r in rows['verl_tail_resume']]==[2]
    assert rows['verl_tail_diagnostic'][-1]==rows['verl_tail_resume'][-1]
    baseline=LOCAL/'verl_tail_diagnostic_20261109/checkpoints/global_step_2'
    resumed=LOCAL/'verl_tail_resume_20261109/checkpoints/global_step_2'
    hashes={str(p.relative_to(resumed)):sha(p) for p in sorted(resumed.rglob('*')) if p.is_file()}
    identity={name:sha(baseline/name)==h for name,h in hashes.items()}
    tensors=json.loads((OUT/'tail_tensor_comparison.json').read_text())
    assert all(r['keys_equal'] and not r['mismatch'] for r in tensors.values())
    target=OUT/'tail_resume_checkpoint_2'
    if target.exists():raise ValueError('preserve previous export')
    shutil.copytree(resumed,target)
    for name,h in hashes.items():assert sha(target/name)==h, name
    for name,log in logs.items():(OUT/(name+'.log')).write_text(log)
    report={'status':'passed_native_odd_tail_diagnostic_and_new_process_resume','formal_sft':False,'paid_calls':0,
        'diagnostic_rows':3,'batch_sizes':[2,1],'update_metrics':rows,
        'uninterrupted_vs_resumed_file_byte_identity':identity,
        'uninterrupted_vs_resumed_tensor_identity':tensors,
        'persistent_checkpoint':str(target),'checkpoint_files_sha256':hashes,
        'full_checkpoint_export_readback_verified':True,
        'scope':'short synthetic native batch-1 tail integration and new-process continuation; historical 49K 20-to-21 capacity remains separate'}
    (OUT/'tail_resume_verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    (target/'complete.json').write_text(json.dumps({'verified':True,'files_sha256':hashes},indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('checkpoint_files_sha256',)}))


if __name__=='__main__':main()
