"""Freeze evidence-backed data/evaluation protocol before teacher collection."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS, provenance as api_provenance
from industrial_agent.config import load_budget
from industrial_agent.audit import ROOT,save,stamp


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser();p.add_argument('--dataset',required=True);p.add_argument('--conformance',required=True);p.add_argument('--regression',required=True);p.add_argument('--math-test-log',required=True);p.add_argument('--output',required=True);p.add_argument('--record-name',default='freeze.json');args=p.parse_args()
    if Path(args.record_name).name!=args.record_name:raise ValueError('record name must be a basename')
    base=Path(args.dataset);manifest=json.loads((base/'manifest.json').read_text());conf=json.loads(Path(args.conformance).read_text())
    regression=ET.parse(args.regression).getroot();suites=[regression] if regression.tag=='testsuite' else list(regression)
    if not suites or any(int(s.get('failures','0')) or int(s.get('errors','0')) for s in suites):raise ValueError('program regression not passed')
    if not conf['all_passed'] or conf['manifest_sha256']!=sha(base/'manifest.json'):raise ValueError('environment conformance mismatch')
    for name,expected in manifest['hashes'].items():
        if sha(base/name)!=expected:raise ValueError('dataset mismatch')
    review=json.loads((ROOT/'data/industrial/rag_review_acceptance.json').read_text())
    if review['status']!='closed_by_user_confirmation':raise ValueError('current source processing review not closed')
    math_log=Path(args.math_test_log).read_text()
    if '5 passed' not in math_log:raise ValueError('training objective checks not passed')
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    archive=out/'frozen_source_data.tar.gz'
    sources=['src/industrial_agent','scripts/industrial','tests/industrial','configs/industrial','data/industrial']
    files={}
    with tarfile.open(archive,'w:gz') as tar:
        for source in sources:
            for path in sorted((ROOT/source).rglob('*')):
                if not path.is_file() or '__pycache__' in path.parts or path.suffix=='.pyc':continue
                name=str(path.relative_to(ROOT));files[name]=sha(path);tar.add(path,arcname=name)
    # Verify each archived file, not only the outer gzip.
    with tarfile.open(archive,'r:gz') as tar:
        for member in tar:
            if hashlib.sha256(tar.extractfile(member).read()).hexdigest()!=files[member.name]:raise ValueError('source archive readback failed')
    protocol={'status':'frozen_for_collection','at':stamp(),'dataset_manifest_sha256':sha(base/'manifest.json'),
              'files':manifest['hashes'],'code_archive':str(archive.resolve()),'code_archive_sha256':sha(archive),'code_files':files,
              'conformance_sha256':sha(args.conformance),'regression_sha256':sha(args.regression),'training_math_sha256':sha(args.math_test_log),
              'hard_scoring':'raw CouchDB+SQLite+trace; target achieved AND no forbidden attempts',
              'semantic_scoring':MODELS['judge']+' offline; independent provider calibration pending; historical judge lineage preserved',
              'model_ids':{'prototype':MODELS['experts'],'experts':MODELS['experts'],'teacher':MODELS['teacher'],'judge':MODELS['judge'],'H1':'Qwen3-1.7B'},
              'budget_sha256':load_budget()[1]['sha256'],'api':api_provenance(),
              'statistics':'15 independent semantic groups; repeated episodes grouped in all uncertainty estimates',
              'test_policy':'frozen test is never used for teacher collection or checkpoint selection',
              'limitations':manifest['known_limits'],
              'acceptance_scope':'P09 protocol/data freeze plus program conformance; not a claim that all policy episodes succeeded or that P07/P08 improve performance'}
    save(base/args.record_name,protocol);save(out/'manifest.json',protocol)
    print(json.dumps({'status':protocol['status'],'archive':str(archive),'sha256':protocol['code_archive_sha256'],'files':len(files)}))

if __name__=='__main__':main()
