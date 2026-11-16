"""Publish source revision 2; preserve the previous frozen manifest and archive."""
import hashlib
import json
import os
from pathlib import Path
import tarfile

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'artifacts/industrial/verl_single_route_20261109'


def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as stream:
        while block:=stream.read(8*1024*1024):h.update(block)
    return h.hexdigest()


def write(p, obj, replace=False):
    if p.exists() and not replace:raise ValueError('immutable version already exists')
    raw=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode()
    tmp=p.with_name(p.name+'.staging')
    with tmp.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    try:os.replace(tmp,p)
    except OSError:
        if not p.exists() or p.read_bytes()!=raw:raise
    assert p.read_bytes()==raw


def main():
    assert '2 passed' in (OUT/'app_failures_recheck.log').read_text()
    previous=OUT/'experiment.json'
    manifest=json.loads(previous.read_text())
    # This revision records a test expectation correction after the deliberate
    # 1024 -> controlled 512 rollout cap change, without changing data acceptance.
    test_log=OUT/'verl_single_tests_v2.log'
    assert '10 passed' in test_log.read_text()
    files={k:v for k,v in manifest['frozen_files'].items()
           if not k.startswith(('src/','scripts/','configs/','tests/','data/'))}
    archive=OUT/'source_bundle_v2.tar.gz'
    if archive.exists():raise ValueError('source revision already archived')
    with tarfile.open(archive,'w:gz') as tar:
        for folder in ('src/industrial_agent','scripts/industrial','configs/industrial','tests/industrial','data/industrial/benchmark_v4'):
            for p in sorted((ROOT/folder).rglob('*')):
                if not p.is_file() or '__pycache__' in p.parts or p.suffix=='.pyc' or p.name=='verl_active_experiment.json':continue
                name=str(p.relative_to(ROOT));files[name]=sha(p);tar.add(p,arcname=name)
    with tarfile.open(archive) as tar:
        for item in tar:
            assert hashlib.sha256(tar.extractfile(item).read()).hexdigest()==files[item.name]
    files[str(archive.relative_to(ROOT))]=sha(archive)
    files[str(test_log.relative_to(ROOT))]=sha(test_log)
    for name in ('evaluation_protocol_v2.json','official_data_audit.json','inference_49152_actual_1024.json','tail_tensor_comparison.json','tail_resume_verification.json','app_full_regression_v2.log','app_failures_recheck.log'):
        p=OUT/name;files[str(p.relative_to(ROOT))]=sha(p)
    manifest.update(frozen_files=files,source_revision=2,training_seeds=[73,74,75],evaluation_protocol=str((OUT/'evaluation_protocol_v2.json').relative_to(ROOT)),parent_manifest=str(previous.relative_to(ROOT)),
                    parent_manifest_sha256=sha(previous),
                    revision_reason='Freeze corrected controlled 512-token regression, optional-dependency skip, isolated historical-calibration test, acceptance root isolation, explicit SFT seed and actual backend selection. Historical failures and archives retained.')
    target=OUT/'experiment_v2.json';write(target,manifest)
    write(ROOT/'configs/industrial/verl_active_experiment.json',{'manifest':str(target.relative_to(ROOT)),'sha256':sha(target)},replace=True)
    print(json.dumps({'source_revision':2,'frozen_files':len(files),'formal_training_accepted':False}))


if __name__=='__main__':main()
