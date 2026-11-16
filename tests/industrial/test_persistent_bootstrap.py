"""Recovery preflight must reject corrupt artifacts before any DB mutation."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile

import pytest

MODULE=Path(__file__).resolve().parents[2]/'scripts/industrial/bootstrap_persistent.py'
spec=importlib.util.spec_from_file_location('industrial_bootstrap_under_test',MODULE)
bootstrap=importlib.util.module_from_spec(spec);spec.loader.exec_module(bootstrap)


def test_prepare_alias_never_replaces_existing_local_state(tmp_path):
    live=tmp_path/'live';live.mkdir();(live/'state.sqlite').write_bytes(b'existing state')
    persistent=tmp_path/'persistent';persistent.mkdir()
    result=bootstrap.alias_if_absent(live,persistent)
    assert result['status']=='existing_preserved' and not live.is_symlink()
    assert (live/'state.sqlite').read_bytes()==b'existing state'
    alias=tmp_path/'new'
    assert bootstrap.alias_if_absent(alias,persistent)['status']=='persistent_alias_created'
    assert alias.resolve()==persistent


@pytest.mark.parametrize('corrupt',['runtime','couchdb'])
def test_corrupt_snapshot_is_rejected_before_business_restore(tmp_path,monkeypatch,corrupt):
    snapshot=tmp_path/'snapshot';runtime=snapshot/'runtime';couch=snapshot/'couchdb';runtime.mkdir(parents=True);couch.mkdir()
    (snapshot/'complete.json').write_text(json.dumps({'verified':True}))
    stage=tmp_path/'checkpoint';stage.mkdir();(stage/'runs').mkdir();(stage/'documents').mkdir();(stage/'manifest.json').write_text(json.dumps({'files':[]}))
    archive=runtime/'runtime_rag.tar.gz'
    with tarfile.open(archive,'w:gz') as t:t.add(stage,arcname='checkpoint')
    (runtime/'manifest.json').write_text(json.dumps({'archive':archive.name,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}))
    (couch/'industrial_test.json').write_text('{}')
    (couch/'manifest.json').write_text(json.dumps({'databases':[{'name':'industrial_test','file':'industrial_test.json','sha256':'wrong'}]}))
    if corrupt=='runtime':archive.write_bytes(b'corrupt archive')
    mutations=[]
    monkeypatch.setattr(bootstrap.subprocess,'run',lambda *a,**kw:mutations.append(a))
    with pytest.raises(ValueError,match='hash mismatch|checksum mismatch'):bootstrap.restore_snapshot(snapshot,'test-python')
    assert mutations==[]
