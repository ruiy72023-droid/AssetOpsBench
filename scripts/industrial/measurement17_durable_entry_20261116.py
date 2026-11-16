"""Add the verified response-preservation layer to the fixed 17-case adapter.

Local preparation does not grant execution. The original independent scope
approval and exact-final-file readiness checks remain mandatory.
"""
import argparse
import contextlib
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import measurement17_20261116 as measurement
import durable_collection_io_20261116 as durable

OUT=measurement.OUT/'durable_observer'
SPOOL=Path('/opt/industrial-runtime/durable-api-spool/measurement17_20261116')

def prepare():
    measurement.verify_source()
    manifest=measurement.check()
    assert not OUT.exists()
    OUT.mkdir()
    writer=durable.DurableWriter(OUT,SPOOL/'offline_smoke')
    probes=[]
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        for i in range(4):
            p=Path(folder)/('%02d.json'%i)
            value={'synthetic_offline_probe':True,'index':i,'text':'中文 durable measurement '*128}
            writer(p,value)
            assert measurement.read(p)==value
            probes.append({'index':i,'sha256':measurement.sha(p),'bytes':p.stat().st_size})
    measurement.write(OUT/'actual_filesystem_smoke.json',{'passed':True,'tests':probes,'api_calls':0})
    root=measurement.ROOT
    paths=[Path(__file__).resolve(),Path(durable.__file__).resolve(),
        root/'tests/industrial/test_durable_collection_io_20261116.py',
        measurement.OUT.parent/'durable_collection_io_tests.xml',OUT/'actual_filesystem_smoke.json',
        measurement.OUT/'offline_readiness.json']
    measurement.write(OUT/'manifest.json',{'parent_manifest_sha256':measurement.sha(measurement.OUT/'manifest.json'),
        'files':{str(p):measurement.sha(p) for p in paths},'only_json_response_storage_changed':True,
        'models_messages_tasks_scoring_budgets_unchanged':True,'fixed_case_count':len(manifest['cases']),
        'independent_actual_egress_grant_still_required':True,'exact_final_file_checks_still_required':True,
        'network_retries':0,'requests_sent':0,'execution_authorized':False})
    return {'prepared_cases':17,'response_storage_smoke_tests':4,'requests_sent':0,'execution_authorized':False}


def check():
    measurement.verify_source()
    original=measurement.check()
    observer=measurement.read(OUT/'manifest.json')
    assert observer['parent_manifest_sha256']==measurement.sha(measurement.OUT/'manifest.json')
    for path,digest in observer['files'].items():
        assert measurement.sha(path)==digest,path
    return {'verified_cases':len(original['cases']),'observer_sha256':measurement.sha(OUT/'manifest.json'),'requests_sent':0}


def execute(grant):
    check()
    # Validate before opening any provider, including all original exact-file
    # and independent approval checks. Then preserve every JSON response locally.
    measurement.grant_check(grant)
    original=measurement.pilot.write
    writer=durable.DurableWriter(measurement.OUT,SPOOL/'actual_records')
    measurement.pilot.write=writer
    old_write=measurement.write
    measurement.write=writer
    try:
        writer(measurement.OUT/'execution_observer_binding.json',{'observer_manifest_sha256':measurement.sha(OUT/'manifest.json'),
            'grant_sha256':measurement.sha(grant),'parent_manifest_sha256':measurement.sha(measurement.OUT/'manifest.json')})
        return measurement.execute(grant)
    finally:
        measurement.pilot.write=original
        measurement.write=old_write

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','check','execute'])
    parser.add_argument('--grant',type=Path)
    args=parser.parse_args()
    if args.mode=='execute' and args.grant is None:
        parser.error('Actual independent scope grant required')
    result=prepare() if args.mode=='prepare' else check() if args.mode=='check' else execute(args.grant)
    print(json.dumps(result,ensure_ascii=False),flush=True)
